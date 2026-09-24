"""Per-label floors against a measured false-positive budget.

The numbers in these fixtures are the ones measured on this library, not invented ones."""

import unittest

import calibrate
import floors


def curve(pairs, clean_frames=100000, positive_frames=20000):
    """An operating curve from [(threshold, clean_hits, positive_hits, positive_kept)]."""
    rows = []
    for t, c, p, kept in pairs:
        c_rate = 1000.0 * c / clean_frames
        p_rate = 1000.0 * p / positive_frames
        rows.append({"threshold": t, "clean_per_1000": round(c_rate, 3),
                     "positive_per_1000": round(p_rate, 3),
                     "separation": round(p_rate / c_rate, 1) if c_rate else None,
                     "positive_kept": kept})
    return rows


class BudgetUnitsTests(unittest.TestCase):
    def test_the_interval_is_computed_from_the_SAMPLING_rate(self):
        """A detection is per sampled frame. Dividing by 24000/1001 instead of 2 fps would
        understate the interval ~12x and make every label look twelve times worse."""
        self.assertEqual(floors.minutes_per_false_box(1.0, sample_fps=2.0), 8.3)
        self.assertEqual(floors.minutes_per_false_box(1.0, sample_fps=24.0), 0.7)

    def test_a_rate_of_zero_has_no_interval_rather_than_an_infinite_one(self):
        self.assertIsNone(floors.minutes_per_false_box(0.0))
        self.assertIsNone(floors.minutes_per_false_box(None))

    def test_a_tighter_rate_is_a_longer_interval(self):
        self.assertGreater(floors.minutes_per_false_box(0.1), floors.minutes_per_false_box(1.0))


class BudgetFloorTests(unittest.TestCase):
    """The LOWEST threshold within budget, not the highest."""

    C = curve([(0.20, 400, 900, 100.0), (0.30, 90, 700, 78.0),
               (0.40, 40, 560, 62.0), (0.50, 4, 300, 33.0), (0.60, 0, 90, 10.0)])

    def test_it_picks_the_lowest_threshold_that_meets_the_budget(self):
        """Once the budget is met, a higher floor buys nothing measurable and costs recall."""
        got = floors.budget_floor(self.C, budget_per_1000=0.5)
        self.assertEqual(got["threshold"], 0.40)      # 0.40 clean/1k, not 0.50's 0.04

    def test_a_tighter_budget_forces_a_higher_floor(self):
        self.assertEqual(floors.budget_floor(self.C, budget_per_1000=0.05)["threshold"], 0.50)

    def test_no_affordable_floor_returns_None_rather_than_the_least_bad_one(self):
        """Silently returning the highest row would ship an unaffordable label as if it passed."""
        self.assertIsNone(floors.budget_floor(self.C, budget_per_1000=0.0001, max_floor=0.45))

    def test_the_max_floor_ceiling_is_respected(self):
        self.assertIsNone(floors.budget_floor(self.C, budget_per_1000=0.001, max_floor=0.40))


class SeparationTests(unittest.TestCase):
    def test_a_label_that_separates_somewhere_counts_as_separating(self):
        """A label can be indistinguishable low and discriminating higher up; judging it at one
        point would discard it."""
        c = curve([(0.20, 500, 100, 100.0), (0.50, 10, 400, 40.0)])
        self.assertTrue(floors.separates(c))

    def test_a_zero_clean_rate_with_any_positive_firing_is_the_strongest_separation(self):
        """operating_curve reports separation None there (no division) — that must not read as
        'does not separate'."""
        c = [{"threshold": 0.5, "clean_per_1000": 0.0, "positive_per_1000": 2.0,
              "separation": None, "positive_kept": 50.0}]
        self.assertTrue(floors.separates(c))

    def test_zero_on_both_sides_does_not_separate(self):
        c = [{"threshold": 0.5, "clean_per_1000": 0.0, "positive_per_1000": 0.0,
              "separation": None, "positive_kept": 0.0}]
        self.assertFalse(floors.separates(c))

    def test_a_label_that_fires_more_on_clean_content_never_separates(self):
        c = curve([(0.20, 300, 60, 100.0), (0.40, 130, 26, 43.0), (0.60, 40, 8, 13.0)])
        self.assertFalse(floors.separates(c))


class MaleGenitaliaTests(unittest.TestCase):
    """The measured case this module exists for: 1.3 firings per 1000 clean frames against 0.3 on
    positive content — 0.4x, four times more on content certified to contain no nudity."""

    MEASURED = curve([(0.20, 130, 6, 100.0), (0.30, 90, 4, 66.0),
                      (0.40, 55, 3, 50.0), (0.50, 20, 1, 16.0), (0.60, 6, 0, 0.0)],
                     clean_frames=100000, positive_frames=20000)

    def test_it_is_turned_OFF_not_given_a_higher_floor(self):
        """Raising the floor silences the false positives and the true ones together. Shipping it
        quiet is worse than shipping it off: a quiet label still occasionally covers a child's face
        in a G-rated film and nobody can tell why."""
        got = floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED)
        self.assertEqual(got["verdict"], "off")
        self.assertIsNone(got["floor"])
        self.assertIn("certified to contain no nudity", got["why"])

    def test_an_off_label_is_ABSENT_from_the_shipping_floors(self):
        """Present-but-quiet is how a disabled label comes back: a later caller reads the dict,
        finds a number, and masks with it."""
        sol = floors.solve({"MALE_GENITALIA_EXPOSED": self.MEASURED})
        self.assertEqual(floors.shipping_floors(sol), {})
        self.assertEqual(floors.review_only(sol), [])
        self.assertEqual(len(floors.disabled(sol)), 1)

    def test_no_budget_however_generous_turns_it_back_on(self):
        for b in (0.001, 0.5, 5.0, 1000.0):
            self.assertEqual(
                floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED,
                                   budget_per_1000=b)["verdict"], "off", b)


class BreastLabelTests(unittest.TestCase):
    """FEMALE_BREAST_EXPOSED measured 5.3x, the best-separating label on the larger set."""

    MEASURED = curve([(0.20, 300, 1600, 100.0), (0.30, 120, 1400, 87.0),
                      (0.40, 45, 1150, 72.0), (0.50, 8, 700, 44.0), (0.60, 1, 240, 15.0)])

    def test_it_ships_with_a_floor_and_a_human_readable_interval(self):
        got = floors.solve_label("FEMALE_BREAST_EXPOSED", self.MEASURED, budget_per_1000=0.5)
        self.assertEqual(got["verdict"], "mask")
        self.assertEqual(got["floor"], 0.40)
        self.assertEqual(got["minutes_per_false_box"], 18.5)
        self.assertIn("one false box per 18.5 minutes", got["why"])

    def test_it_appears_in_the_shipping_floors(self):
        """Explicit about the budget: the default is a judgement call that has already been revised
        once, and a test that silently tracks it would stop testing anything."""
        sol = floors.solve({"FEMALE_BREAST_EXPOSED": self.MEASURED}, budget_per_1000=0.5)
        self.assertEqual(floors.shipping_floors(sol), {"FEMALE_BREAST_EXPOSED": 0.40})

    def test_the_shipped_default_budget_does_not_refuse_the_best_label_in_the_set(self):
        """The first default (0.5 per 1000) refused FEMALE_BREAST_EXPOSED at a measured 0.583,
        despite 10.5x separation and 34 hand-confirmed true positives behind it. Refusing the
        strongest label in the set is how you can tell a budget was chosen for tidiness rather than
        from the cost of being wrong."""
        measured = curve([(0.20, 60, 1900, 100.0), (0.40, 45, 1150, 72.0), (0.60, 8, 400, 25.0)],
                         clean_frames=100000, positive_frames=20000)
        got = floors.solve_label("FEMALE_BREAST_EXPOSED", measured)
        self.assertEqual(got["verdict"], "mask")

    def test_a_budget_so_tight_that_recall_collapses_demotes_it_to_review(self):
        """Signal is real but the affordable floor keeps too little of it — the moment still gets
        raised, it just cannot be auto-approved."""
        got = floors.solve_label("FEMALE_BREAST_EXPOSED", self.MEASURED, budget_per_1000=0.02)
        self.assertEqual(got["verdict"], "review")
        self.assertEqual(got["floor"], 0.60)
        self.assertIn("keeps only", got["why"])


class ReviewVerdictTests(unittest.TestCase):
    def test_a_separating_label_with_no_affordable_floor_is_review_not_off(self):
        """BUTTOCKS_EXPOSED measured 1.2x — weak but real. Throwing it away loses signal; masking
        with it puts boxes over swimwear."""
        c = curve([(0.20, 900, 900, 100.0), (0.40, 400, 600, 66.0), (0.60, 200, 400, 44.0)])
        got = floors.solve_label("BUTTOCKS_EXPOSED", c, budget_per_1000=0.5, max_floor=0.60)
        self.assertEqual(got["verdict"], "review")
        self.assertEqual(got["floor"], 0.60)
        self.assertIn("over the 0.50 budget", got["why"])

    def test_review_labels_are_listed_separately_from_shipping_ones(self):
        c = curve([(0.20, 900, 900, 100.0), (0.60, 200, 400, 44.0)])
        sol = floors.solve({"BUTTOCKS_EXPOSED": c}, budget_per_1000=0.5)
        self.assertEqual(floors.shipping_floors(sol), {})
        self.assertEqual(floors.review_only(sol), [("BUTTOCKS_EXPOSED", 0.60)])


class SeparationAtTheChosenRowTests(unittest.TestCase):
    """The measured failure that changed budget_floor: a label shipped at a threshold where it did
    not discriminate, because its absolute rate was low on BOTH sides."""

    # FEMALE_GENITALIA_EXPOSED as actually measured on 2026-09-23: 0.379 per 1000 on positive
    # content against 0.365 on clean at floor 0.20. That is 1.04x. It is noise.
    NOISE_LOW = curve([(0.20, 365, 76, 100.0), (0.40, 90, 60, 79.0), (0.55, 4, 40, 53.0)],
                      clean_frames=1000000, positive_frames=200000)

    def test_a_row_that_meets_the_budget_but_does_not_separate_is_not_chosen(self):
        """A budget alone rewards a label for being QUIET rather than for being right, and quiet is
        exactly what a useless label looks like."""
        got = floors.budget_floor(self.NOISE_LOW, budget_per_1000=3.0, min_separation=1.5)
        self.assertIsNotNone(got)
        self.assertGreater(float(got["threshold"]), 0.20)
        self.assertGreaterEqual(floors.row_separation(got), 1.5)

    def test_separating_somewhere_else_on_the_curve_does_not_qualify_a_row(self):
        """The old code checked separation across the WHOLE curve and the budget at ONE row, so a
        label could inherit its credibility from a threshold it was not going to be shipped at."""
        c = curve([(0.20, 400, 80, 100.0), (0.60, 1, 90, 22.0)])   # 4.0/1000 both sides at 0.20
        self.assertTrue(floors.separates(c))
        got = floors.budget_floor(c, budget_per_1000=10.0, min_separation=1.5)
        self.assertEqual(got["threshold"], 0.60)

    def test_a_zero_clean_rate_still_qualifies(self):
        """Fired on positive content and never on clean is the strongest separation there is, and
        row_separation reports it as None rather than as a number."""
        c = [{"threshold": 0.5, "clean_per_1000": 0.0, "positive_per_1000": 2.0,
              "separation": None, "positive_kept": 80.0}]
        self.assertIsNone(floors.row_separation(c[0]))
        self.assertIsNotNone(floors.budget_floor(c, budget_per_1000=3.0))

    def test_zero_on_both_sides_is_not_separation(self):
        r = {"threshold": 0.5, "clean_per_1000": 0.0, "positive_per_1000": 0.0}
        self.assertEqual(floors.row_separation(r), 0.0)

    def test_a_label_that_never_separates_within_budget_is_review_not_mask(self):
        got = floors.solve_label("X", curve([(0.20, 400, 80, 100.0), (0.60, 200, 40, 51.0)]),
                                 budget_per_1000=10.0)
        self.assertIn(got["verdict"], ("review", "off"))
        self.assertNotEqual(got["verdict"], "mask")


class UnmeasuredTests(unittest.TestCase):
    def test_a_label_that_never_fired_on_positive_content_is_unmeasured_not_off(self):
        """'off' is a claim about what the label does. 'unmeasured' is an admission that the data
        cannot support a claim — those are different and must not be merged."""
        c = curve([(0.20, 50, 0, 0.0), (0.60, 2, 0, 0.0)])
        got = floors.solve_label("ANUS_EXPOSED", c)
        self.assertEqual(got["verdict"], "unmeasured")
        self.assertIsNone(got["floor"])
        self.assertIn("nothing to separate", got["why"])

    def test_an_empty_curve_is_unmeasured_rather_than_an_exception(self):
        self.assertEqual(floors.solve_label("X", [])["verdict"], "unmeasured")
        self.assertEqual(floors.solve_label("X", None)["verdict"], "unmeasured")

    def test_an_unmeasured_label_ships_nothing(self):
        sol = floors.solve({"ANUS_EXPOSED": curve([(0.20, 50, 0, 0.0)])})
        self.assertEqual(floors.shipping_floors(sol), {})
        self.assertEqual(len(floors.disabled(sol)), 1)


class WholeSolutionTests(unittest.TestCase):
    CURVES = {
        "FEMALE_BREAST_EXPOSED": curve([(0.40, 45, 1150, 72.0), (0.60, 1, 240, 15.0)]),
        "MALE_GENITALIA_EXPOSED": curve([(0.40, 55, 3, 50.0), (0.60, 6, 0, 0.0)]),
        "BUTTOCKS_EXPOSED": curve([(0.40, 400, 600, 66.0), (0.60, 200, 400, 44.0)]),
        "ANUS_EXPOSED": curve([(0.40, 5, 0, 0.0)]),
    }

    def test_every_label_gets_exactly_one_verdict(self):
        sol = floors.solve(self.CURVES)
        self.assertEqual(set(sol), set(self.CURVES))
        self.assertEqual(sol["FEMALE_BREAST_EXPOSED"]["verdict"], "mask")
        self.assertEqual(sol["MALE_GENITALIA_EXPOSED"]["verdict"], "off")
        self.assertEqual(sol["BUTTOCKS_EXPOSED"]["verdict"], "review")
        self.assertEqual(sol["ANUS_EXPOSED"]["verdict"], "unmeasured")

    def test_the_table_leads_with_the_labels_that_must_change(self):
        text = floors.format_solution(floors.solve(self.CURVES))
        lines = [l.split()[0] for l in text.splitlines()[1:]]
        self.assertEqual(lines[0], "MALE_GENITALIA_EXPOSED")
        self.assertEqual(lines[-1], "FEMALE_BREAST_EXPOSED")

    def test_the_three_lists_partition_the_labels(self):
        sol = floors.solve(self.CURVES)
        seen = (set(floors.shipping_floors(sol))
                | {k for k, _ in floors.review_only(sol)}
                | {k for k, _ in floors.disabled(sol)})
        self.assertEqual(seen, set(self.CURVES))

    def test_an_empty_solution_says_so_rather_than_printing_a_bare_header(self):
        self.assertEqual(floors.format_solution({}), "no labels measured")
        self.assertEqual(floors.format_solution(None), "no labels measured")


class AgreementWithCalibrateTests(unittest.TestCase):
    """floors consumes calibrate.operating_curve directly — the shapes must not drift apart."""

    def test_a_real_operating_curve_solves_without_adaptation(self):
        c = calibrate.operating_curve(
            clean_scores=[0.21, 0.24, 0.28] + [0.9] * 0,
            positive_scores=[0.3, 0.45, 0.5, 0.55, 0.62, 0.7, 0.8, 0.88, 0.91, 0.95],
            clean_frames=50000, positive_frames=10000)
        got = floors.solve_label("FEMALE_BREAST_EXPOSED", c)
        self.assertIn(got["verdict"], ("mask", "review"))
        self.assertIsNotNone(got["floor"])

    def test_floors_anchors_from_the_other_end_than_calibrate_best_floor(self):
        """calibrate.best_floor takes the HIGHEST threshold keeping enough positive signal, which
        was right when only a ratio existed. Given a real base rate, anchor on the base rate."""
        c = curve([(0.20, 10, 900, 100.0), (0.30, 6, 850, 94.0),
                   (0.40, 3, 800, 88.0), (0.50, 1, 750, 83.0)])
        self.assertEqual(calibrate.best_floor(c, min_positive_kept=80.0)["threshold"], 0.50)
        self.assertEqual(floors.budget_floor(c, budget_per_1000=0.5)["threshold"], 0.20)


if __name__ == "__main__":
    unittest.main()
