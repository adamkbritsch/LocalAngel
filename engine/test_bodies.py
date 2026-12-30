"""What a sentence says of a naked body or of sex, for the middle position of a switch (bodies.py)."""
import unittest

import bodies
import plan


def _entry(said, leaf=37, root="Sex", **more):
    return dict({"tag_id": 1, "leaf_id": leaf, "root": root, "mapped_to": "nudity", "type": "audiovisual", "description": said}, **more)


class BodyTests(unittest.TestCase):
    def test_what_is_named_naked_or_as_sex_stays_at_no_level(self):
        for said in ("A nude woman walks through a garden.", "A man's buttocks are visible.", "A woman's breasts are covered by her arms.", "A man and a woman have sex.",
                     "A man performs oral sex on a woman.", "A stripper dances for a man.", "A man wears a bondage outfit.", "A woman is seen without a top.", "They undress each other.",
                     "A woman's dress is see-through.", "A man gropes a woman.", "A man thrusts his hips.", "A man kneels in front of another man.", "A nude woman is shown from the waist up.", ""):
            self.assertIsNone(bodies.grade(_entry(said)), said)

    def test_the_rest_is_for_the_pictures(self):
        for said, leaf, root, want in (
                ("A man and a woman kiss in bed.", 37, "Sex", "PG-13"), ("A man kisses a woman against a wall.", 37, "Sex", "PG-13"),
                ("A man ogles a woman.", 36, "Sex", "PG"), ("A woman dances suggestively.", 36, "Sex", "PG"), ("A woman sits on a man's lap.", 36, "Sex", "PG-13"),
                ("A neon sign advertises an adult club.", 36, "Sex", "PG-13"), ("Two nude men, visible from the waist up, hose each other down.", 41, "Nudity & Immodesty", "PG-13"),
                ("A nude woman is shown from the shoulders up.", 41, "Nudity & Immodesty", "PG-13"), ("A man is seen in his underwear.", 45, "Nudity & Immodesty", "PG-13"),
                ("Four men wear togas.", 45, "Nudity & Immodesty", "PG")):
            self.assertEqual(bodies.grade(_entry(said, leaf, root)), want, said)

    def test_somebody_young_and_an_attack_are_hard(self):
        """Not asked of any picture, and never left in: what is only told of it, too."""
        for said, leaf in (("Two teenagers are on the carpet, kissing, and one rolls over the other.", 37), ("A man says a man married underage girls.", 40), ("A student sits on a man's lap.", 36),
                           ("A cheerleader dances suggestively.", 36), ("A young woman kisses a man in bed.", 37), ("A man kisses his friend's daughter.", 37), ("A man attacks a woman.", 40), ("Two high school friends kiss.", 37)):
            self.assertTrue(bodies.hard(_entry(said, leaf)), said)
            self.assertIsNone(bodies.grade(_entry(said, leaf)), said)
        self.assertTrue(bodies.hard(_entry("A man holds a woman down.", 37, assault=True)))
        self.assertEqual(bodies.hard(_entry("A man and a woman have sex.", 38)), (), "that is nothing new to these rows")
        self.assertIn("may be under 18", bodies.because(_entry("A teenage boy kisses a teenage girl in bed.")))

    def test_the_three_rows_are_the_pages(self):
        for said, leaf, root, key in (("A nude woman.", 42, "Nudity & Immodesty", "nudity"), ("They have sex.", 38, "Sex", "sex"), ("A man ogles a woman.", 36, "Sex", "suggestive")):
            self.assertEqual((bodies.ROWS[plan.group_of(_entry(said, leaf, root))["key"]], plan.setting_of(_entry(said, leaf, root))), (key, key))
        self.assertEqual(set(bodies.ROWS.values()), set(bodies.KINDS))
        self.assertLessEqual(set(bodies.KINDS), set(plan.SETTINGS))

    def test_with_the_mode_off_and_at_g_every_one_is_filtered(self):
        for said, leaf, root in (("A man ogles a woman.", 36, "Sex"), ("A man and a woman kiss in bed.", 37, "Sex"), ("A man takes a bath.", 41, "Nudity & Immodesty")):
            tag = _entry(said, leaf, root)
            self.assertEqual([plan.action_for({"set": {"trust": False}, "rule": plan.RULE}, tag, None, l) for l in ("G", "PG", "PG-13")], ["filter"] * 3, said)
            self.assertEqual(plan.action_for(None, tag, None, "G"), "filter")
            self.assertEqual(plan.action_for(None, tag, None, "PG-13"), "filter", "nobody looked: its sentence is no proof")
            row = plan.summary([tag], "PG-13", None)[0]["tags"][0]
            self.assertEqual((row["default"], row["open"]), ("keep", True), "the page is told a guess, and that it is one")
            self.assertEqual(plan.action_for(None, dict(tag, read={"stays": None, "why": ""}), None, "PG-13"), "filter", "and where the pictures say so")
            self.assertEqual(plan.action_for(None, dict(tag, read={"stays": "PG-13", "why": ""}), None, "PG-13"), "keep")


if __name__ == "__main__":
    unittest.main()
