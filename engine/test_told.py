"""told.py: what VidAngel's own people wrote of a scene, as a black screen says it. The sentences here
are OURS, in the shape theirs have: this repository is public and their list is not in it. What the
rules do to theirs is counted and read outside it (CLAUDE.md, "comes first")."""

import shutil
import tempfile
import unittest
from unittest import mock

import captions
import describe
import told
import whodoes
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

    def test_the_example_the_settings_page_gives_of_each_wording(self):
        self.every((("A man stabs another man in the chest.", "A man stabs another man in the chest.",
                     "A man stabs another man.", "A man hurts another man."),), ["graphic violence"])

    def test_exact_wording_where_the_word_is_muted_is_pgs_line(self):
        known = lambda w: w in ("sex", "sexual", "sexually")  # noqa: E731
        muted = lambda w: known(w) and describe.MUTED  # noqa: E731
        for raw in ("A man and a woman have sex.", "A man sexually assaults a woman in a barn.", "Two people talk about sex."):
            exact, plain = told.line(raw, ["a sex scene"], "PG-13", known)[0], told.line(raw, ["a sex scene"], "PG", known)[0]
            self.assertIn("sex", exact)
            self.assertEqual(told.line(raw, ["a sex scene"], "PG-13", muted)[0], plain)
            self.assertNotIn("sex", plain)
        said = "A man stabs another man in the chest."              # nothing else is told less plainly for it
        self.assertEqual(told.line(said, ["violence"], "PG-13", muted)[0], said)

    def test_the_sentence_waits_for_the_reason_that_is_shown(self):
        """told.events and describe.plan both ask how long the reason above takes to read: PG's, where "sex" is muted."""
        tracks, moments, timeline = screen([("a", 1, 9, "A man and a woman talk.")], label="Sex", category="nudity")
        for muted, level in ((False, "PG-13"), (True, "PG")):
            banned = lambda w: w in ("sex", "sexual") and (describe.MUTED if muted else True)  # noqa: E731,B023
            asked, real = [], captions.lines_for
            with mock.patch.object(captions, "lines_for", lambda *a, **kw: (asked.append(kw["tier"]), real(*a, **kw))[1]):
                told.events(tracks, moments, timeline, RATE, "PG-13", banned)
                describe.plan(tracks, moments, [], RATE, tier="PG-13", banned=banned)
            self.assertEqual(asked, [level, level])

    def test_what_stays_out_at_every_level_stays_out_at_every_wording(self):
        for tier in ("PG-13", "PG", "G"):
            for raw in ("A teenage girl undresses.", "A naked boy runs away.", "A girl stands on a stage in her underwear."):
                self.assertEqual([x for x, _why in told.lines(raw, ["nudity"], tier) if x], [], (tier, raw))

    def test_violence_says_what_happened_and_less_of_it_the_lower_the_level(self):
        """What the violence is, always; toned down with the level (user-dictated 2026-12-27)."""
        self.every((
            ("A man drowns another man.", "A man drowns another man.", "A man drowns another man.",
             "A man hurts another man, who does not get up again."),
            ("A man is beaten to death.", "A man is beaten to death.", "A man is killed.", "A man is hurt and does not get up again."),
            ("A man shoots another man in the chest with an old gun.",
             "A man shoots another man in the chest with an old gun.", "A man shoots another man with an old gun.",
             "A man hurts another man."),
            ("A man slaps a woman.", "A man slaps a woman.", "A man slaps a woman.", "A man hurts a woman."),
            ("Two boys fight in a barn.", "Two boys fight in a barn.", "Two boys fight in a barn.", "Two boys fight in a barn."),
            ("Nothing but their outlines can be made out.", None, None, None),
            ("A bloody dead man is lying there.", "A man lies dead.", "A man lies dead.", "A man lies still."),
        ), ["graphic violence"])

    def test_who_does_it_to_whom_stays_at_every_level(self):
        for tier in ("PG-13", "PG", "G"):
            line, _why = told.line("A man slashes another man's back with a broken bottle.", ["graphic violence"], tier)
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

    def test_the_next_sentence_says_he_and_her(self):
        """Decided 2026-12-29: the first names a teenager, and the second was shown as if grown people were meant."""
        for raw, why in (("A teenage girl sits beside a man on a couch. He strokes her hair and kisses her.", "a sex scene"),
                         ("Three teenage couples kiss. A man and a woman kiss as well.", "kissing"),
                         ("A man and a woman lie in bed together. A baby sleeps beside them.", "a sex scene"),
                         ("A father washes his son. He is in the bathtub.", "nudity"),
                         ("A student shuts a door. The man takes off her coat and her shirt.", "graphic violence"),
                         ("A sixteen-year-old climbs through a window. She lies down on a bed.", "graphic violence")):
            for tier in ("PG-13", "PG", "G"):
                got = told.lines(raw, [why], tier)
                self.assertEqual([t for t, _w in got if t], [], (tier, raw))
                self.assertEqual(set(w for _t, w in got), {"names a child"}, raw)
        for raw in ("A teenage boy runs across a road. A car hits him.", "A boy falls off a wall. A man hits a guard with the butt of a rifle.",
                    "A girl hides under a table. Glass showers over a man as he shoots at a door."):
            self.assertTrue([t for t, _w in told.lines(raw, ["graphic violence"], "PG-13") if t], raw)

    def test_somebody_young_in_a_scene_of_a_body_is_one_answer(self):
        def m(label, *said, **over):
            return dict({"category": "nudity" if label in ("Sex", "Kissing") else "violence", "label": label,
                         "vidangel": {"tags": [], "descriptions": list(said)}}, **over)
        yes, no = self.assertTrue, self.assertFalse
        yes(told.young([m("Sex", "A teenage girl laughs. Someone turns off a lamp.")]))
        yes(told.young(m("Sex", "A teenage girl laughs.")))
        # One entry names the young one, another has the body.
        yes(told.young([m("Graphic Violence", "A boy is hit by a man."), m("Kissing", "A man and a woman kiss.")]))
        yes(told.young([m("Graphic Violence", "A teenage boy runs. Somebody undresses.")]))
        # Only the sound is taken: filed among the words, and about a body all the same.
        yes(told.young([m("Sex", "A teenage couple is heard.", category="language")]))
        no(told.young([m("Graphic Violence", "A boy is hit by a man.")]))
        no(told.young([m("Sex", "A man and a woman kiss.")]))
        # A word that is muted names nobody, and in an ordinary scene it is no scene of a body whoever is near.
        word = m("Profanity", "son of a b*tch", category="language")
        no(told.young([word]))
        no(told.young([m("Sex", "A man and a woman kiss."), word, m("Profanity", "boy", category="language")]))
        no(told.young([dict(word, vidangel={"tags": [1]})], [
            {"tag_id": 1, "category": "language", "description": "d*mn", "va_start": 60.0, "va_end": 66.0},
            {"tag_id": 2, "category": "nudity", "description": "A teenage girl kisses a boy.", "va_start": 66.0, "va_end": 72.0}]))
        # Nobody described anything: it cannot tell.
        no(told.young([m("Sex")]))
        no(told.young([]))
        no(told.young(None, None))

    def test_an_entry_near_by_says_who_she_is(self):
        def row(tag, at, said, category="nudity"):
            return {"tag_id": tag, "category": category, "description": said, "va_start": at, "va_end": at + 6.0, "local_start": at, "local_end": at + 6.0}
        scene = {"id": "m2", "category": "nudity", "label": "Sex", "vidangel": {"tags": [2]}}
        her = row(2, 100.0, "He kisses her on a couch.")
        self.assertTrue(told.young([scene], [row(1, 90.0, "A man leads a teenage girl to a couch."), her]))
        self.assertTrue(told.young([scene], [her, row(3, 130.0, "A teenage girl gets dressed.")]))
        self.assertFalse(told.young([scene], [row(1, 40.0, "A man leads a teenage girl to a couch."), her]))
        # A boy who is only hit near by is in another scene, and a remark about a girl is nobody in this one.
        self.assertFalse(told.young([scene], [row(1, 90.0, "A boy is hit by a man.", "violence"), her]))
        self.assertFalse(told.young([scene], [row(1, 90.0, "Someone talks about a girl's body.", "language"), her]))

    def test_nothing_is_said_on_such_a_black_screen_and_the_rest_of_the_film_is_told(self):
        tracks = [{"id": "m1", "start_frame": 0, "end_frame": 480}, {"id": "m2", "start_frame": 1200, "end_frame": 1680},
                  {"id": "m3", "start_frame": 480, "end_frame": 720}]
        moments = [{"id": "m1", "category": "nudity", "label": "Sex", "start_frame": 0, "end_frame": 480, "decision": "blackout", "vidangel": {"tags": [1]}},
                   {"id": "m3", "category": "violence", "label": "Graphic Violence", "start_frame": 480, "end_frame": 720, "decision": "blackout", "vidangel": {"tags": [3]}},
                   {"id": "m2", "category": "nudity", "label": "Sex", "start_frame": 1200, "end_frame": 1680, "decision": "blackout", "vidangel": {"tags": [2]}}]

        def row(tag, a, b, said, category="nudity"):
            return {"tag_id": tag, "category": category, "description": said, "va_start": a + 500.0 * (tag == 2), "va_end": b + 500.0 * (tag == 2), "local_start": a, "local_end": b}
        rows = [row(1, 0.0, 20.0, "A teenage girl laughs. A man kisses her neck."), row(3, 20.0, 30.0, "A man hits a guard with a chair.", "violence"),
                row(2, 50.0, 70.0, "A man and a woman kiss.")]
        self.assertEqual(told.quiet(tracks, moments, rows), [(0, 720)])
        for tier in ("PG-13", "PG", "G"):
            said = [(e["stretch"], e["text"]) for e in told.events(tracks, moments, rows, "24/1", tier) if e["text"]]
            self.assertEqual([t for a, t in said if a == 0 and ("kiss" in t or "girl" in t or "neck" in t)], [], tier)
            self.assertIn((1200, "A man and a woman kiss."), said)
        self.assertEqual(told.quiet(tracks, moments, None), [])
        self.assertEqual(told.quiet(["t"], [], None), [])

    def test_no_picture_is_described_where_the_abuse_of_a_child_is_marked(self):
        mark = {"id": "m1", "category": "violence", "label": "Child Abuse", "start_frame": 0, "end_frame": 480, "decision": "blackout", "vidangel": {"tags": [1]}}
        rows = [{"tag_id": 1, "category": "violence", "description": "A man beats his young son.", "va_start": 0.0, "va_end": 20.0, "local_start": 0.0, "local_end": 20.0}]
        with mock.patch.object(told.levels, "floor", return_value={told.levels.CHILD}):
            self.assertTrue(told.child_hurt([mark], rows))
            self.assertEqual(told.quiet([{"id": "m1", "start_frame": 0, "end_frame": 480}], [mark], rows), [(0, 480)])
        with mock.patch.object(told.levels, "floor", return_value=set()):
            self.assertFalse(told.child_hurt([mark], rows))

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


class ADeathIsSaidTests(unittest.TestCase):
    """Decided 2026-12-29: somebody's death is the plot, so every level says it, G in its own words."""

    def lines(self, raw):
        return [told.line(raw, ["graphic violence"], t)[0] for t in ("PG-13", "PG", "G")]

    def test_at_every_level(self):
        for raw, pg, g in (
                ("A woman is shot in the head with a crossbow.", "A woman is shot and killed.", "A woman is hurt and does not get up again."),
                ("A boy shoots a woman in the head with an old rifle.", "A boy shoots and kills a woman.",
                 "A boy hurts a woman, who does not get up again."),
                ("A woman strangles another woman to death with a scarf.", "A woman kills another woman.",
                 "A woman hurts another woman, who does not get up again."),
                ("A woman snaps a zombie's neck.", "A woman kills a zombie.", "A woman hurts a zombie, who does not get up again."),
                ("A man slits a woman's throat at dinner.", None, "A man hurts a woman, who does not get up again."),
                ("Two women drown.", "Two women drown.", "Two women lie still and do not get up again."),
                ("A boy dies in a hospital bed near his sister.", None, "A boy is very sick and does not get up again.")):
            got = self.lines(raw)
            self.assertEqual(got[2], g, raw)
            if pg:
                self.assertEqual(got[1], pg, raw)
            self.assertRegex(got[1], "kill|die|drown", raw)

    def test_a_wound_is_not_a_death(self):
        for raw in ("A woman is stabbed in the belly with a fork.", "A boy is shot in the chest with an arrow.", "A man is hit on the head with a pan."):
            for line in self.lines(raw):
                self.assertNotRegex(line or "", "kill|die|get up again", raw)

    def test_what_is_only_said_shown_or_played_is_none(self):
        for raw in ("A woman explains to a boy that he should shoot himself in the head.", "A boy pretends to be dead.",
                    "A woman pulls a rabbit's head off during a magic trick.", "The head of a doll is torn off.",
                    "A man performs brain surgery on a woman.", "A girl slaps a boy across the face with an open hand.",
                    "A box hits a woman in the face and throws a woman off a roof.", "A human brain floats in a jar."):
            for line in self.lines(raw):
                self.assertNotRegex(line or "", "kill|does not get up", raw)

    def test_whoever_is_eaten_or_burnt_to_nothing_is_dead(self):
        self.assertEqual(self.lines("A dragon eats a woman."),
                         ["A dragon eats a woman.", "A dragon kills a woman.", "A dragon hurts a woman, who does not get up again."])
        self.assertEqual(self.lines("Two boys are disintegrated by a ray gun.")[2], "Two boys are hurt and do not get up again.")
        for raw in ("A woman eats an animal.", "A dragon eats a sandwich.", "A boy hits a dragon with a broom as it eats an animal."):
            for line in self.lines(raw):
                self.assertNotRegex(line or "", "kill|get up again", raw)

    def test_a_dead_body_is_a_dead_somebody(self):
        self.assertEqual(self.lines("A woman pushes a man's dead body into a well.")[1:], ["A man lies dead.", "A man lies still."])

    def test_it_is_told_of_the_right_one(self):
        self.assertEqual(self.lines("A boy is bitten by an animal and dies.")[2], "A boy is hurt and does not get up again.")
        self.assertEqual(self.lines("A woman causes a boy to fall and die.")[2], "A boy is hurt and does not get up again.")
        self.assertEqual(self.lines("Two women carry a headless body.")[1], "Someone has been killed.")
        self.assertEqual(self.lines("Blood sprays as a boy uses an axe to decapitate a woman.")[1], "A boy kills a woman.")

    def test_whoever_goes_down_under_fire(self):
        for raw, thirteen, g in (
                ("A woman is gunned down.", "A woman is shot and killed.", "A woman is hurt and does not get up again."),
                ("Two women gun down a man with rifles.", "Two women shoot and kill a man.", "Two women hurt a man, who does not get up again."),
                ("A woman mows down three men.", "A woman shoots and kills three men.", "A woman hurts three men, who do not get up again."),
                ("A boy is shot dead in his boat.", None, "A boy is hurt and does not get up again."),
                ("A woman shoots a boy and his head explodes.", None, "A woman hurts a boy, who does not get up again."),
                ("A woman is riddled with bullets.", "A woman is riddled with bullets.", "A woman is hurt and does not get up again."),
                ("A boy is run through with a lance.", "A boy is run through with a lance.", "A boy is hurt and does not get up again."),
                ("A woman chokes a man until he stops moving.", None, "A woman hurts a man, who does not get up again."),
                ("The back of her head explodes.", None, "A woman is hurt and does not get up again."),
                ("A woman is burned alive.", "A woman is burned alive.", "A woman is hurt and does not get up again.")):
            got = self.lines(raw)
            self.assertEqual(got[2], g, raw)
            self.assertRegex(got[1], "kill", raw)
            if thirteen:
                self.assertEqual(got[0], thirteen, raw)
        for raw in ("A kite is shot down.", "A woman shoots down a drone.", "A woman shoots down a long corridor.", "A plane is shot down and crashes.",
                    "A woman is shot down but gets back up.", "A tree is cut down.", "A woman shoots a dead man.", "A woman looks as though her head explodes."):
            for line in self.lines(raw):
                self.assertNotRegex(line or "", "kill|not get up again", raw)
        self.assertEqual(self.lines("A woman cuts a boy down from a rope.")[2], "A woman helps a boy down.")

    def test_a_blade_through_somebody_is_in_them_and_not_in_who_holds_it(self):
        """27 sentences of the lists named the one who stabs as the one who is hurt (2026-12-29)."""
        for raw in ("A woman stabs a boy through the shoulder.", "A woman impales a boy twice through the arm with a fork.", "A woman shoots a boy through the knee."):
            self.assertEqual(self.lines(raw)[2], "A woman hurts a boy.", raw)
            self.assertNotEqual(self.lines(raw)[1], "A woman is hurt.", raw)

    def test_somebody_dead_already_lies_dead(self):
        self.assertNotRegex(self.lines("A dead man who has been cut in half is dragged over a road.")[1], "kill")

    def test_someone_who_wants_to_die(self):
        got = self.lines("A woman ties a scarf to commit suicide.")
        self.assertEqual(got[2], "A woman wants to hurt herself.")
        self.assertNotIn("again", got[2])


class LookedAfterTests(unittest.TestCase):
    """Decided 2026-12-29: who is operated on or has a wound seen to is the plot. At G nearly every such line was nothing."""

    def test_at_every_level(self):
        for raw, pg, g in (
                ("Two women perform surgery to remove a splinter from a boy's foot.", "Two women operate on a boy.", "Two women help a boy."),
                ("A woman performs surgery on a boy's ear.", "A woman operates on a boy.", "A woman helps a boy."),
                ("A boy undergoes surgery.", "A boy is being operated on.", "A boy is being taken care of."),
                ("A woman sews up her own wound.", None, "A woman is hurt and takes care of herself."),
                ("Two boys pull glass out of a woman's bleeding foot.", "Two boys treat a woman's wound.", "Two boys help a woman, who is hurt."),
                ("A woman bandages another woman's arm.", None, "A woman helps another woman, who is hurt."),
                ("A boy pulls a spear out of a creature's bloody toe.", "A creature is hurt.", "A creature is hurt."),
                ("A woman removes an arrow from a boy's shoulder.", "A boy is hurt.", "A boy is hurt.")):
            for tier, want in (("PG", pg), ("G", g)):
                got = told.line(raw, ["graphic violence"], tier)[0]
                self.assertTrue(got, raw)
                if want:
                    self.assertEqual(got, want, raw)

    def test_no_care_is_made_up(self):
        for raw in ("A woman takes a drink from a glass.", "A boy talks about an operation.", "A woman wears a bandage on her arm.", "A woman dresses a boy.",
                    "A woman pulls an arrow from a dead man's back.", "Ants crawl over a bandage on a boy's arm.", "A boy cuts a piece of paper."):
            self.assertIsNone(whodoes.tended(raw), raw)
        self.assertEqual(told.line("A woman pulls a knife out of a man's leg and stabs him again.", ["graphic violence"], "G")[0], "A woman hurts a man.")

    def test_what_a_level_can_say_of_an_assault_is_said_of_it(self):
        listed = lambda w: w == "sexually"  # noqa: E731
        self.assertEqual(told.line("A man sexually assaults a neighbor.", ["a sexual assault"], "PG-13", listed)[0], "A man sexually assaults a neighbor.")
        self.assertNotIn("sexually", told.line("A man sexually assaults a neighbor.", ["a sexual assault"], "PG", listed)[0] or "")
        self.assertEqual(told.line("Two women dance together sexually.", ["sexual content"], "G", listed)[0], "Two women dance together.")


class ReadOverAThousandListsTests(unittest.TestCase):
    """What was still false or no sentence on 60,000 descriptions (2026-12-29), in sentences of ours."""

    def say(self, s, reasons=("graphic violence",)):
        return tuple(" ".join(t for t, _ in (told.line(x, list(reasons), g) for x in told.sentences(s)) if t) for g in ("PG-13", "PG", "G"))

    def test_nothing_is_said_that_did_not_happen(self):
        for s, want in (
                ("A severed muddy head is visible.", ("Someone has been killed.",) * 2 + ("Someone was hurt and did not get up again.",)),
                ("A severed goat head is seen.", ("A goat has been killed.",) * 2 + ("A goat was hurt and did not get up again.",)),
                ("Two men look at blood in the sink.", ("Two men look at blood in the sink.", "", "")),
                ("A woman raises a man by his throat.", ("A woman raises a man by his throat.",) * 2 + ("A woman hurts a man.",)),
                ("A man lifts a cat by the neck.", ("A man lifts a cat by the neck.",) * 2 + ("A man lifts a cat.",)),
                ("Two men sit in a boat. One man chokes the other.", ("Two men sit in a boat. A man chokes another man.",) * 2
                 + ("Two men sit in a boat. A man hurts another man.",)),
                ("A woman kicks her leg up on a stage.", ("A woman kicks her leg up on a stage.", "A woman lifts her leg up on a stage.", "")),
        ):
            self.assertEqual(self.say(s), want, s)

    def test_every_sentence_comes_to_an_end(self):
        """"Boys' heads" went round for good in whodoes.mend, and a film with such a line stood still (2026-12-29)."""
        self.assertEqual(self.say("A cook uses his ladle to hit two boys' heads and one boy's arm.")[2], "A cook hurts two boys and one boy.")
        for whose in ("boys'", "boys\u2019", "boy's", "boys',", "boys's", "boys''"):
            for level in ("PG-13", "PG", "G"):
                told.line("A man hits two %s heads and hurts two %s" % (whose, whose), ["graphic violence"], level)
        # And whatever else is found one day costs its line, never the film.
        with mock.patch.object(whodoes, "_nobodys", lambda t: t):
            self.assertIsNone(whodoes.mend("A cook hurts two boys' heads"))

    def test_one_word_is_no_sentence_and_no_crash(self):
        for s in ("Hurts", "A", "Hurts,", ""):
            whodoes.mend(s)

    def test_who_is_to_hurt_himself(self):
        for s in ("A man orders a woman to commit suicide.", "A man convinces a woman to commit suicide."):
            for line in self.say(s)[1:]:
                self.assertEqual(line, "A man tells a woman to hurt herself.")
        self.assertEqual(self.say("A man attempts to commit suicide.")[2], "A man wants to hurt himself.")

    def test_blood_is_whose_the_sentence_before_says(self):
        self.assertEqual(self.say("A teenage girl drops a glass. Blood is seen on her thumb and arm.")[0],
                         "A teenage girl drops a glass. A teenage girl has blood on her arm.")
        self.assertEqual(self.say("Her sleeves and dress are covered in blood.")[0], "A woman has blood on her clothes.")
        self.assertNotIn("dre ", self.say("Blood is on the dress.")[0])

    def test_the_number_goes_by_what_the_sentence_is_about(self):
        for s, want in (("A man falls from a high ladder and is seen lying on the ground.", "A man falls from a high ladder and is lying on the ground."),
                        ("Two men fall off a bridge and are shown falling through the air.", "Two men fall off a bridge and are falling through the air."),
                        ("A truck with men and a woman is hit by a train.", "A truck with men and a woman is hit by a train."),
                        ("A man collides with several bins but is unharmed.", "A man collides with several bins but is unharmed.")):
            self.assertEqual(self.say(s)[0], want)
        self.assertEqual(self.say("A truck with men and a woman is hit by a train.")[2], "People in a truck are hurt.")

    def test_somebodys_own_head_or_hand_is_not_somebody_else(self):
        for s, pg, g in (("A man pushes a woman and she hits her head on the wall.", "A man pushes a woman and she bangs her head on the wall.",
                          "A man pushes a woman and she is hurt."),
                         ("A woman begins to cut her hand.", "A woman begins to cut herself.", "A woman begins to hurt herself.")):
            self.assertEqual(self.say(s)[1:], (pg, g))

    def test_hit_with_a_gun_and_a_kiss(self):
        self.assertEqual(self.say("A man pistol whips another man in the jaw.")[1:], ("A man hits another man with a gun.", "A man hurts another man."))
        self.assertEqual(self.say("A man is pistol whipped.")[1:], ("A man is hit with a gun.", "A man is hurt."))
        self.assertEqual(self.say("A man takes off a woman's coat and dress and they kiss.", ("nudity",))[2], "A man and a woman kiss.")
        self.assertEqual(self.say("A woman packs a suitcase with her back to the camera.")[0], "A woman packs a suitcase.")


class FilmsNobodyReadTests(unittest.TestCase):
    """The rules were read off eight films, and on two nobody had read a word came through and ten
    acts went unsaid (2026-12-29). What holds on a film nobody has read is a last check a level,
    and a way down for what a level's own words cannot say."""
    V = ["graphic violence"]

    def test_who_was_maimed_is_told_and_not_how(self):
        for raw, pg13, g in (
                ("A man chops a man's head off with an axe.", "A man kills another man with an axe.",
                 "A man hurts another man, who does not get up again."),
                ("Three men have their heads blown off by machine gun fire.",
                 "Three men are killed by machine gun fire.", "Three men are hurt and do not get up again."),
                ("One man's arm is shot in half.", "One man is badly hurt.", "One man is hurt."),
                ("A cannonball takes a man's head off.", "A man is killed.", "A man is hurt and does not get up again."),
                ("Dismembered dead men are seen.", "Several men lie dead.", "Several men lie still.")):
            self.assertEqual([told.line(raw, self.V, t)[0] for t in ("PG-13", "PG", "G")], [pg13, pg13, g], raw)

    def test_whoever_carries_it_is_not_the_one_who_was_hurt(self):
        self.assertEqual(told.line("A man carries a woman's severed head.", self.V, "PG")[0], "A woman has been killed.")
        self.assertEqual(told.line("A man's intestines spill onto the deck of a boat.", self.V, "PG-13")[0], "A man is badly hurt.")

    def test_what_was_done_to_somebody_is_not_lost_with_how_it_is_shown(self):
        """Read off what the last check had cost the learning films."""
        for raw, pg13, g in (
                ("An unconscious boy is shown from being struck with a rock.", "A boy lies unconscious.",
                 "A boy lies unconscious."),
                ("Some photos show bloody dead men and more dead men hanging from a tree.", "Photos of dead men are shown.", None),
                ("A severed foot is seen lying on a beach.", "Someone is badly hurt.", "Someone is hurt."),
                ("Blood is seen across her face.", "A woman has blood on her face.", "A woman is hurt."),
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
        self.assertEqual(told.line("A man drowns.", self.V, "G")[0], "A man lies still and does not get up again.")
        self.assertEqual(told.line("A man grabs a woman, binds her, undresses her, and sexually assaults her.",
                                   ["a sexual assault"], "G")[0], "A man grabs a woman and hurts her.")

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

    def told(self, sentence, reason="graphic violence"):
        return [told.line(sentence, [reason], t, None)[0] for t in ("PG-13", "PG", "G")]

    def test_what_a_cut_leaves_is_a_sentence_or_nothing(self):
        for s, want in (
                ("A woman tells a crowd of men and women that she will neuter them.", "A woman talks to a crowd of men and women."),
                ("A boy eats a cookie laced with fentanyl.", "A boy eats a cookie."),
                ("A man hits a woman in a boat, and then hits her with an oar.", None)):
            for got in self.told(s)[1:]:
                self.assertFalse(got and (got.endswith((" laced.", ",.", " who.")) or told._TOLD_WHAT.search(got.rstrip("."))), got)
                if want and got:
                    self.assertEqual(got, want)
        for half in ("A man's leg is as he holds a rope.", "A woman slides the tip of a sword.", "A man runs the blade of a knife and smiles."):
            self.assertTrue(told._NO_SENTENCE.search(half.rstrip(".")), half)
        for whole in ("A man is with a woman", "A man is as tall as a tree", "A woman runs a hand along the wall", "A man slides the knife under a door",
                      "A man asks a woman how old she was when she met him"):
            self.assertIsNone(told._NO_SENTENCE.search(whole), whole)

    def test_the_same_blow_is_said_once(self):
        for s, want in (("A woman hurts a man, then hurts him", "A woman hurts a man"), ("A man hurts a woman and then hurts her", "A man hurts a woman"),
                        ("A man hurts another man while boxing and hurts him", "A man hurts another man while boxing"),
                        ("A woman hurts a man, who then hurts her", None), ("A man hurts a woman, pulls her hair, and hurts her", None)):
            self.assertEqual(told._hurt_once(s), want or s)

    def test_a_drug_is_taken_by_whoever_has_it_on_the_nose(self):
        self.assertEqual(self.told("A woman wipes cocaine off a man's upper lip.", "drug or alcohol use"),
                         ["A man has taken cocaine.", "A man has taken drugs.", None])
        self.assertEqual(self.told("A woman wipes cocaine off a shelf.", "drug or alcohol use"), [None] * 3)
        self.assertEqual(self.told("A man wipes soup off a woman's chin.")[0], "A man wipes soup off a woman's chin.")

    def test_a_birth_is_no_wound(self):
        self.assertEqual(self.told("A woman's hands are bloody after giving birth."), ["A woman has had a baby."] * 3)

    def test_a_needle_that_helps_is_no_wound(self):
        self.assertEqual(self.told("A girl gives two men an injection into the shoulder."),
                         ["A girl gives two men an injection into the shoulder.", "A girl gives two men a shot.", "A girl gives two men medicine."])
        self.assertIn("shot of whiskey", self.told("A woman gives a man a shot of whiskey.")[0])

    def test_love_is_not_sex(self):
        self.assertEqual(self.told("A woman tells a man that she loves him."), ["A woman tells a man that she loves him."] * 3)
        self.assertEqual(self.told("A woman tells a man about making love.")[0], "A woman talks about sex.")

    def test_only_a_picture_of_it(self):
        for what in ("An illustration", "A sketch", "A mural"):
            self.assertEqual(self.told("%s shows a man having sex with a woman." % what, "a sex scene"), [None] * 3)

    def test_the_window_is_the_point(self):
        self.assertEqual(self.told("A woman pushes a man out of a third-floor window.")[1], "A woman pushes a man out of a third-floor window.")

    def test_how_much_of_somebody_is_seen_is_not_said(self):
        self.assertEqual(self.told("A woman is seen bathing from the stomach up.", "nudity")[0], "A woman is bathing.")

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
            "A man punches another man in the face in a barn.", "A man pulls another man off a tractor.",
            "A man kneels on another man's throat.", "A man kicks another man in the knee. A boy hits "
            "him in the head with a spade and knocks him out."))]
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

    def test_the_model_says_where_they_are(self):
        got, _why = self.both("A man is shot down.", "A man exits a car and gestures.")
        self.assertEqual(got, ["A man is at a car and gestures.", "A man is shot and killed."])

    def test_how_it_ends_may_come_after_the_line_that_says_what_happened(self):
        """Drive 1:12:39: a woman sees what was done in the elevator."""
        got, _why = self.both("A man is kicked in the head.", "A man stands in a room.",
                              "A man lies motionless while a woman observes him.")
        self.assertEqual(got, ["A man is kicked.", "A man lies motionless while a woman observes him."])

    def test_a_place_two_agree_on_goes_with_the_act(self):
        got, _why = self.both("A man is beaten to death.", "A man looks at a wall.",
                              "A man attacks another man in an elevator.")
        self.assertEqual(got[0], "A man is killed in an elevator.")
        # Two places named as often as each other are none.
        got, _why = self.both("A man is beaten to death.", "A man attacks another man in an elevator.",
                              "A man attacks another man in a kitchen.")
        self.assertEqual(got[0], "A man is killed.")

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


class WhoIsHurtAndHowMuchIsTold(unittest.TestCase):
    """WORDING 27: a thing with blood on it hurts nobody, what one does to another goes before the blood on his hands, two with
    blood are both named, and a hand up a skirt is not told below PG-13. Made-up sentences: V violence, S a scene of a body."""

    def test_what_is_said_at_each_level(self):
        for kind, said, *want in (
                ("V", "A woman's chin is covered in blood as a man slaps her.",
                 "A man slaps a woman.", "A man slaps a woman.", "A man hurts a woman."),
                ("V", "The two can be seen kicking each other.",
                 "The two are kicking each other.", "The two are kicking each other.", "The two are hurting each other."),
                ("V", "A woman waves a bloody hammer.",
                 "A woman waves a bloody hammer.", "A woman waves a hammer.", "A woman waves a hammer."),
                ("V", "A bloody scalpel lies on a tray.",
                 None, None, None),
                ("V", "A bloody arrow protrudes from a man's thigh.",
                 "A man has blood on him.", "A man is hurt.", "A man is hurt."),
                ("V", "A bloody spear is pulled from a woman's side.",
                 "A bloody spear is pulled from a woman's side.", "A spear is pulled from a woman's side.", "A spear is pulled from a woman's side."),
                ("V", "Blood is seen on a man's elbow and a girl's chin.",
                 "A man and a girl have blood on them.", "A man and a girl are hurt.", "A man and a girl are hurt."),
                ("V", "A boy and a woman have blood on their hands.",
                 "A boy and a woman have blood on their hands.", "A boy and a woman are hurt.", "A boy and a woman are hurt."),
                ("V", "A man and a teenage girl are smeared with blood.",
                 "A man and a teenage girl have blood on them.", "A man and a teenage girl are hurt.", "A man and a teenage girl are hurt."),
                ("V", "A bloody severed toe is found in a drawer.",
                 "Someone is badly hurt.", "Someone is badly hurt.", "Someone is hurt."),
                ("V", "A severed robot hand crawls over a desk.",
                 None, None, None),
                ("V", "A man feeds a human arm into a wood chipper.",
                 "Someone is badly hurt.", "Someone is badly hurt.", "Someone is hurt."),
                ("V", "A deer carcass hangs in a barn.",
                 "A deer lies dead.", "A deer lies dead.", "A deer lies still."),
                ("V", "Dogs are seen eating a bloody carcass.",
                 None, None, None),
                ("V", "A man drags the carcass of a goat.",
                 "A goat lies dead.", "A goat lies dead.", "A goat lies still."),
                ("V", "A man walks away, leaving a trail of blood.",
                 "A man walks away.", "A man walks away.", "A man walks away."),
                ("V", "A man snaps another man's wrist.",
                 "A man snaps another man's wrist.", "A man badly hurts another man.", "A man hurts another man."),
                ("V", "A man crushes a woman's foot in a torture device.",
                 "A man crushes a woman's foot in a torture device.", "A man badly hurts a woman.", "A man hurts a woman."),
                ("V", "A woman puts a needle into another woman's neck.",
                 "A woman puts a needle into another woman's neck.", "A woman is given a shot.", "A woman is given medicine."),
                ("V", "A man hangs himself to commit suicide.",
                 "A man hangs himself to commit suicide.", "A man hurts himself.", "A man hurts himself."),
                ("V", "A bruised and bloody man sits on a chair.",
                 "A man has blood on him.", "A man is hurt.", "A man is hurt."),
                ("V", "A man mentions buying marijauna.",
                 "A man talks about marijuana.", "A man talks about drugs.", None),
                ("V", "A teenage girl is stabbed in the arm. A man bandages her arm.",
                 "A teenage girl is stabbed in the arm. / A man bandages her arm.", "A teenage girl is stabbed. / A man bandages her arm.", "A teenage girl is hurt. / A man helps a teenage girl, who is hurt."),
                ("V", "A woman is tied to a tree. A man hits her.",
                 "A woman is tied to a tree. / A man hits her.", "A woman is tied to a tree. / A man hits her.", "A woman is tied to a tree. / A man hurts her."),
                ("S", "A woman walks around in a bra and a skirt.",
                 "A woman walks.", "A woman walks.", "A woman walks."),
                ("S", "A man and a woman french kiss on a sofa.",
                 "A man and a woman french kiss on a sofa.", "A man and a woman kiss on a sofa.", "A man and a woman kiss on a sofa."),
                ("S", "A man slides his hand up a woman's skirt.",
                 "A man slides his hand up a woman's skirt.", None, None),
                ("S", "A dancer performs a private dance for a man in a private room.",
                 "A dancer performs a private dance for a man in a private room.", "A dancer dances for a man.", "A dancer dances."),
                ("S", "A woman dances exotically for a crowd.",
                 "A woman dances exotically for a crowd.", "A woman dances for a crowd.", "A woman dances for a crowd."),
                ("S", "Women dance slowly in lingerie and grind on a sailor.",
                 "Several women dance with a sailor.", "Several women dance with a sailor.", "Several women dance with a sailor."),
                ("S", "A woman walks a man on a leash.",
                 "A woman walks a man on a leash.", "A woman walks a man on a leash.", None),
                ("S", "A woman is seen handcuffed to a bed.",
                 "A woman is seen handcuffed to a bed.", "A woman is seen handcuffed to a bed.", None),
                ("S", "A sign for exotic massage is seen on a door.",
                 "A sign for exotic massage is on a door.", None, None),
                ("S", "A man grabs his private parts.",
                 "A man grabs his private parts.", "A man makes a rude gesture.", "A man makes a rude gesture."),
                ("S", "A man points at a woman's private parts.",
                 "A man points at a woman's private parts.", None, None),
                ):
            why = ["graphic violence"] if kind == "V" else ["nudity"]
            got = [" / ".join(t or "None" for t, _w in told.lines(said, why, tier)) for tier in ("PG-13", "PG", "G")]
            self.assertEqual(got, [str(w) for w in want], said)

    def test_an_act_no_rule_could_word_is_somebody_hurt(self):
        for said, *want in (
                ("Blood sprays over the canvas as a woman behind it is shot with a rifle.", "A woman is shot.", "A woman is shot.", "A woman is hurt."),
                ("A crowd of people are being shot over and over.", None, None, "A crowd of people are being hurt."),
                ("A man kicks and shoves another man to the floor.", None, None, "A man hurts another man."),
                ("A woman is thrown on a bed, slapped, and forced to eat soap.", None, None, "A woman is hurt.")):
            for tier, w in zip(("PG-13", "PG", "G"), want):
                if w:
                    self.assertEqual(told.line(said, ["graphic violence"], tier)[0], w, (said, tier))

    def test_who_falls_dead_is_dead(self):
        for said, literal in (("A guard falls down dead.", "A guard falls down and dies."), ("A woman collapses dead.", "A woman collapses and dies."),
                              ("Several geese fall dead from the sky.", "Several geese fall from the sky and die."), ("A woman drops dead on the floor.", "A woman falls to the floor and dies."),
                              ("A man is shot in the chest and falls over dead.", "A man is shot in the chest and dies.")):
            self.assertEqual(told.line(said, ["violence"], "PG-13")[0], literal)
            self.assertRegex(told.line(said, ["violence"], "G")[0] or "", "not get up again")

        # Knocked down is not killed.
        self.assertEqual(told.line("A large rock falls on a man and kills him.", ["violence"], "G")[0], "A man is hurt and does not get up again.")
        self.assertNotIn("again", told.line("A man punches another man and knocks him down.", ["violence"], "G")[0])

    def test_an_act_that_is_only_shown_is_told(self):
        for said, want in (("A close-up of a wolf attacking a man is visible.", "A wolf is attacking a man."), ("A truck crashing into a fence is shown.", "A truck is crashing into a fence."),
                           ("A dog who falls from a roof is shown.", "A dog falls from a roof."), ("A burning man is seen.", "A man is burning."), ("An explosion is visible.", "An explosion occurs."),
                           ("A man shoots a guard and dead bodies are visible.", "A man shoots a guard.")):
            self.assertEqual(told.line(said, ["violence"], "PG-13")[0], want)
        self.assertIsNone(told.line("A building is shown.", ["violence"], "PG-13")[0])
        self.assertNotIn("is fighting", told.line("A painting of a man fighting a bear is visible.", ["violence"], "PG-13")[0] or "")

    def test_a_drug_only_talked_about_is_not_taken(self):
        for said in ("A man talks about smoking crack.", "A teenage girl jokes about smoking crack.", "A man makes a comment about a king smoking a drug."):
            for tier in ("PG-13", "PG"):
                self.assertRegex(told.line(said, ["drug use"], tier)[0] or "talks about", "talks about", said)
        self.assertEqual(told.line("A man sings a song about taking drugs.", ["drug use"], "PG")[0], "A man sings about drugs.")
        self.assertEqual(told.line("A man smokes crack.", ["drug use"], "PG-13")[0], "A man smokes crack.")

    def test_nobody_is_in_pieces_below_pg13(self):
        for said, plain, soft in (("A man is eaten alive by a wolf.", "A man is killed by a wolf.", "A man lies still and does not get up again."),
                                  ("Two men burst into flames and burn to ashes.", "Two men die.", "Two men lie still and do not get up again."),
                                  ("A man is seen with half of his head missing.", "A man is dead.", "A man lies still and does not get up again."),
                                  ("A teenage girl hits a man with a pole and he explodes into ashes.", "A man dies.", "A man lies still and does not get up again."),
                                  ("A man burns alive.", "A man dies.", "A man is hurt and does not get up again."),
                                  ("A man is squished by a wolf's paw.", "A man is badly hurt.", "A man is hurt."),
                                  ("Two wolves tear a woman in half.", "Two wolves kill a woman.", "A woman lies still and does not get up again."),
                                  ("A woman is seen with a missing leg.", "A woman is badly hurt.", "A woman is hurt."),
                                  ("A wolf squishes a man against a wall.", "A wolf hurts a man.", "A wolf hurts a man."),
                                  ("A man cuts the ear off of another man.", "A man hurts another man.", "A man hurts another man."),
                                  ("A woman talks about her insides coming out of her body.", "A woman talks about someone who was hurt.", "A woman talks about someone who was hurt."),
                                  ("A wolf's remains are visible on a rock.", "A dead wolf is on a rock.", None)):
            self.assertEqual(told.line(said, ["violence"], "PG")[0], plain, said)
            self.assertIn(told.line(said, ["violence"], "G")[0], (soft, None) if soft is None else (soft,), said)
        for said in ("A robot pulls a robot's arm off.", "A boy pulls the head off a doll.", "A man steps on an insect and squishes it.",
                     "A truck falls off a pier with two men inside.", "A woman is wearing a low-cut dress.", "A man crashes his truck into a tree stump."):
            self.assertEqual(told.line(said, ["violence"], "PG")[0], said)

    def test_clothes_torn_off_somebody_are_not_told(self):
        for said in ("Two women rip a man's shirt off during a dance.", "Two guards hold a woman on a table and tear off her clothes.", "A guard sits on top of her while he cuts off her shirt."):
            for tier in ("PG", "G"):
                self.assertNotRegex(told.line(said, ["violence"], tier)[0] or "", "clothes|shirt|table|on top|hurt", said)

    def test_a_syringe_in_a_chest_was_given_to_them(self):
        """What saves somebody is the plot of its scene. In an arm it is somebody's drug."""
        for tier, want in (("PG-13", "A guard has a syringe in their chest."), ("PG", "A guard is given a shot."), ("G", "A guard is given medicine.")):
            self.assertEqual(told.line("A long syringe protrudes from a guard's chest.", ["drug use"], tier)[0], want)
        self.assertEqual(told.line("A dirty syringe protrudes from a man's leg.", ["drug use"], "PG-13")[0], "A man has a syringe in his leg.")
        self.assertNotIn("given", told.line("A syringe protrudes from a man's arm.", ["drug use"], "PG")[0] or "")

    def test_small_slips_of_theirs(self):
        for said, tier, want in (("Two girls scream as Shots are fired outside.", "PG", "Two girls scream as shots are fired outside."),
                                 ("An explosions hurts two guards.", "G", "An explosion hurts two guards."),
                                 ("A robot begins to explode from the inside.", "G", "A robot is hurt."),
                                 ("A girl is screaming as she's burned alive in a furnace.", "G", "A girl is hurt and does not get up again.")):
            self.assertEqual(told.line(said, ["graphic violence"], tier)[0], want)

    def test_a_drivers_and_a_creatures_blood(self):
        """Nobody knows whether a driver is a he, and a creature is an it."""
        for said, want in (("Blood is on a lizard creature's face.", "A creature has blood on its face."),
                           ("A girl's face is bloody.", "A girl has blood on her face.")):
            self.assertEqual(told.line(said, ["graphic violence"], "PG-13")[0], want)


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
