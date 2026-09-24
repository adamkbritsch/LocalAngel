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


class JudgedFloorTests(unittest.TestCase):
    """Floors from detections judged by eye. A rate cannot tell "fired on positive content" from
    "fired CORRECTLY on positive content"; this can, and on real data it changed the answer."""

    # FEMALE_BREAST_EXPOSED exactly as judged 2026-09-23 across 5 titles: 47 true spanning
    # 0.46-0.87 with only THREE below 0.60, and 23 false spanning 0.26-0.58. The proportion matters
    # as much as the range — a fixture with the same span but a flatter true distribution has no
    # clean threshold at 90% recall and tests something else entirely.
    TRUE = [0.46, 0.49, 0.58] + [round(0.60 + 0.006 * i, 3) for i in range(44)]
    FALSE = [0.58, 0.53, 0.49, 0.46, 0.45, 0.42, 0.41, 0.40, 0.39, 0.38, 0.37, 0.36,
             0.35, 0.34, 0.33, 0.32, 0.31, 0.30, 0.29, 0.28, 0.27, 0.26, 0.26]
    ROWS = [(s, True) for s in TRUE] + [(s, False) for s in FALSE]

    def test_the_fixture_matches_what_was_actually_measured(self):
        """A fixture that drifts from the measurement stops testing the finding it was built for."""
        self.assertEqual((len(self.TRUE), len(self.FALSE)), (47, 23))
        self.assertEqual(sum(1 for s in self.TRUE if s >= 0.60), 44)
        self.assertEqual(sum(1 for s in self.FALSE if s >= 0.60), 0)

    def test_it_finds_the_floor_the_rate_data_could_not_see(self):
        """Measured: the rate-derived floor of 0.35 admitted 19 of 23 judged false positives, while
        0.60 kept 94% of the true ones and admitted none."""
        j = floors.floor_from_judged(self.ROWS, target_recall=0.90)
        self.assertEqual(j["false_admitted"], 0)
        self.assertGreaterEqual(j["recall"], 0.85)
        self.assertGreaterEqual(j["threshold"], 0.60)

    def test_it_takes_the_LOWEST_clean_threshold_so_recall_is_maximised(self):
        """Among thresholds admitting nothing false, the lowest keeps the most true."""
        j = floors.floor_from_judged(self.ROWS, target_recall=0.90)
        higher = [r for r in floors.judged_curve(self.ROWS)
                  if r["false_admitted"] == 0 and (r["recall"] or 0) >= 0.90]
        self.assertEqual(j["threshold"], min(r["threshold"] for r in higher))

    def test_when_no_threshold_is_clean_it_says_what_it_gave_up(self):
        """BUTTOCKS_EXPOSED has no clean threshold at all: judged true scores run 0.32-0.80 and
        false 0.32-0.71, so every candidate admits some. Returning None would throw away direct
        evidence in favour of the statistic that was demonstrably wrong."""
        rows = [(0.80, True), (0.60, True), (0.45, True), (0.37, True), (0.32, True),
                (0.71, False), (0.49, False), (0.46, False), (0.34, False), (0.32, False)]
        j = floors.floor_from_judged(rows, target_recall=0.90)
        self.assertIsNotNone(j)
        self.assertGreater(j["false_admitted"], 0)
        self.assertIn("admits", j["compromised"])

    def test_counts_are_reported_beside_the_rates(self):
        """A precision of 1.00 over three detections and over three hundred are different claims."""
        row = floors.judged_curve(self.ROWS)[0]
        self.assertEqual(row["true_total"], len(self.TRUE))
        self.assertEqual(row["false_total"], len(self.FALSE))

    def test_no_true_side_yields_no_judged_floor_rather_than_a_confident_one(self):
        """MALE_GENITALIA_EXPOSED is 0 true / 32 false. There is nothing to keep."""
        self.assertIsNone(floors.floor_from_judged([(0.4, False), (0.5, False)]))

    def test_support_requires_both_sides_and_several_titles(self):
        """Forty judgements from one film measure that film — the same reason grouped
        cross-validation exists."""
        many = [(0.8, True)] * 10 + [(0.3, False)] * 10
        self.assertFalse(floors.judged_support(many, ["a"])["ok"])
        self.assertFalse(floors.judged_support(many, ["a", "b"])["ok"])
        self.assertTrue(floors.judged_support(many, ["a", "b", "c"])["ok"])
        self.assertFalse(floors.judged_support([(0.8, True)] * 10, ["a", "b", "c"])["ok"])


class PreferJudgedTests(unittest.TestCase):
    RATE = {"FEMALE_BREAST_EXPOSED": curve([(0.35, 270, 2400, 100.0), (0.60, 8, 900, 37.0)])}
    JUDGED = {"FEMALE_BREAST_EXPOSED":
              [(s, True) for s in (0.87, 0.85, 0.84, 0.80, 0.76, 0.74, 0.70, 0.65, 0.62, 0.61)]
              + [(s, False) for s in (0.58, 0.53, 0.45, 0.42, 0.39, 0.37, 0.35, 0.31)]}
    TITLES = {"FEMALE_BREAST_EXPOSED": ["a", "b", "c", "d", "e"]}

    def test_the_judged_floor_replaces_the_rate_floor_and_the_old_one_is_kept(self):
        """Keeping rate_floor is what makes the change auditable rather than merely applied."""
        sol = floors.prefer_judged(floors.solve(self.RATE), self.JUDGED, self.TITLES)
        v = sol["FEMALE_BREAST_EXPOSED"]
        self.assertEqual(v["rate_floor"], 0.35)
        self.assertGreaterEqual(v["floor"], 0.60)
        self.assertIn("judged true detection", v["why"])

    def test_an_OFF_verdict_is_never_overturned_by_judged_evidence(self):
        """A label that fires as often on certified-clean content as on positive content is not
        rescued by a floor that happens to separate the handful somebody looked at. Judged evidence
        refines a floor; it does not overturn a base rate."""
        rate = {"X": curve([(0.20, 300, 60, 100.0), (0.60, 40, 8, 13.0)])}
        sol = floors.solve(rate)
        self.assertEqual(sol["X"]["verdict"], "off")
        judged = {"X": [(0.9, True)] * 10 + [(0.2, False)] * 10}
        out = floors.prefer_judged(sol, judged, {"X": ["a", "b", "c"]})
        self.assertEqual(out["X"]["verdict"], "off")
        self.assertIsNone(out["X"]["floor"])

    def test_thin_judged_evidence_leaves_the_rate_floor_alone(self):
        sol = floors.solve(self.RATE)
        out = floors.prefer_judged(sol, {"FEMALE_BREAST_EXPOSED": [(0.9, True), (0.2, False)]},
                                   {"FEMALE_BREAST_EXPOSED": ["a"]})
        self.assertEqual(out["FEMALE_BREAST_EXPOSED"]["floor"], sol["FEMALE_BREAST_EXPOSED"]["floor"])
        self.assertFalse(out["FEMALE_BREAST_EXPOSED"]["judged"]["ok"])

    def test_every_label_reports_its_judged_support_even_when_unused(self):
        out = floors.prefer_judged(floors.solve(self.RATE), {}, {})
        self.assertIn("judged", out["FEMALE_BREAST_EXPOSED"])


class JudgedDemotionTests(unittest.TestCase):
    """Evidence that can only ever improve a verdict is not evidence, it is advocacy."""

    def test_zero_true_across_several_titles_forces_OFF_whatever_the_rate_says(self):
        """MALE_GENITALIA_EXPOSED drifted from off to review on rate arithmetic alone — more
        positive titles add more firings and every one counts as signal to a statistic that cannot
        look at them — while its judged record stayed 0 true out of 12."""
        rate = {"MALE_GENITALIA_EXPOSED": curve([(0.60, 36, 63, 13.0)], 1000000, 1000000)}
        sol = floors.solve(rate)
        self.assertNotEqual(sol["MALE_GENITALIA_EXPOSED"]["verdict"], "off")
        out = floors.prefer_judged(
            sol, {"MALE_GENITALIA_EXPOSED": [(0.3 + 0.02 * i, False) for i in range(12)]},
            {"MALE_GENITALIA_EXPOSED": ["a", "b", "c"]})
        v = out["MALE_GENITALIA_EXPOSED"]
        self.assertEqual(v["verdict"], "off")
        self.assertIsNone(v["floor"])
        self.assertIn("not one was real", v["why"])
        # The support message must describe what HAPPENED, not what did not: it says "not enough to
        # override the rate-derived floor" because placing a floor needs both sides, while turning
        # the label off needs only one, and leaving that text attached reported the opposite.
        self.assertIn("enough to turn the label off", v["judged"]["why"])

    def test_a_poor_precision_at_the_judged_floor_demotes_to_review(self):
        """BUTTOCKS_EXPOSED shipped as a masking label at a floor its own judged record showed
        admitting 11 false positives out of 51 — precision 0.78."""
        rate = {"BUTTOCKS_EXPOSED": curve([(0.35, 1500, 2300, 100.0)], 1000000, 1000000)}
        judged = ([(0.32 + 0.011 * i, True) for i in range(43)]
                  + [(0.32 + 0.03 * i, False) for i in range(13)])
        out = floors.prefer_judged(floors.solve(rate), {"BUTTOCKS_EXPOSED": judged},
                                   {"BUTTOCKS_EXPOSED": ["a", "b", "c", "d", "e", "f"]})
        v = out["BUTTOCKS_EXPOSED"]
        self.assertEqual(v["verdict"], "review")
        self.assertLess(v["judged_floor"]["precision"], floors.MIN_JUDGED_PRECISION)
        self.assertNotIn("BUTTOCKS_EXPOSED", floors.shipping_floors(out))

    def test_a_clean_judged_floor_still_promotes(self):
        """The demotion rule must not make the whole mechanism one-way in the other direction."""
        rate = {"FEMALE_BREAST_EXPOSED": curve([(0.35, 2700, 11500, 100.0)], 1000000, 1000000)}
        judged = ([(0.60 + 0.006 * i, True) for i in range(44)] + [(0.46, True), (0.49, True),
                  (0.58, True)] + [(0.26 + 0.014 * i, False) for i in range(23)])
        out = floors.prefer_judged(floors.solve(rate), {"FEMALE_BREAST_EXPOSED": judged},
                                   {"FEMALE_BREAST_EXPOSED": ["a", "b", "c", "d", "e"]})
        v = out["FEMALE_BREAST_EXPOSED"]
        self.assertEqual(v["verdict"], "mask")
        self.assertGreaterEqual(v["floor"], 0.60)
        self.assertEqual(v["judged_floor"]["false_admitted"], 0)

    def test_a_few_judged_falses_are_not_enough_to_force_off(self):
        """Three detections nobody could find a true one among is not the same claim as twelve."""
        rate = {"X": curve([(0.60, 36, 63, 50.0)], 1000000, 1000000)}
        out = floors.prefer_judged(floors.solve(rate), {"X": [(0.4, False)] * 3},
                                   {"X": ["a", "b", "c"]})
        self.assertNotEqual(out["X"]["verdict"], "off")
