"""Per-label floors against a measured false-positive budget.

The numbers in these fixtures are the ones measured on this library, not invented ones."""

import json
import unittest

import calibrate
import floors
import nudity_labels

# THE EVIDENCE THESE NUMBERS WERE MEASURED ON, frozen. RealJudgedStoreTests and CalibrationAuditTests
# reproduce specific findings — 363 judgements, 90 true, "exactly one contradiction" — and they used
# to read the LIVE store. But the live store is meant to grow: every judging session lands in it, and
# on 2026-10-05 the first session broke twelve tests at once, none of whose findings had changed. So
# the measurement keeps its own copy (git 43f2482, the last commit before that session) and the live
# store is free to do what it is for. "Not a fixture, it is the evidence" still holds: it is THAT
# evidence, kept exactly.
import os as _os
JUDGED_2026_09_24 = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                  "judged_labels.2026-09-24.json")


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


class ModeIsSwitchableTests(unittest.TestCase):
    """The old posture must survive the new one. It is the right calibration for a different job —
    measuring precision, or a run nobody is going to adjudicate — and deleting it would also delete
    the only way to reproduce the numbers already recorded in this repo."""

    MEASURED = MaleGenitaliaTests.MEASURED

    def test_the_default_is_still_the_budget_posture(self):
        """A caller that has not been told about modes must get exactly what it got before, or the
        change is a rewrite pretending to be an option."""
        self.assertEqual(floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED)["verdict"],
                         "off")
        self.assertEqual(
            floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED,
                               mode=floors.MODE_BUDGET),
            floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED))

    def test_an_unknown_mode_raises_rather_than_falling_back_to_budget(self):
        """A typo must not silently restore the goal recall-first exists to replace. The only symptom
        of a silent fallback would be a label quietly turning itself off again."""
        with self.assertRaises(ValueError):
            floors.solve_label("X", self.MEASURED, mode="recall-first")
        with self.assertRaises(ValueError):
            floors.judged_support([], [], mode="")


class RecallFirstRateTests(unittest.TestCase):
    """Under recall-first a false negative is the only real failure, so no rate may turn a label off
    and no rate may promote one to mask."""

    MEASURED = MaleGenitaliaTests.MEASURED
    BREAST = BreastLabelTests.MEASURED if hasattr(BreastLabelTests, "MEASURED") else None

    def test_the_label_the_budget_posture_turns_off_still_raises_a_card(self):
        """This is the whole point. An off label produces no moment, so there is no card to reject,
        nothing in the segment map and no coverage hole — a miss nobody can ever notice. A card
        nobody wanted costs one keystroke."""
        got = floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED, mode=floors.MODE_RECALL)
        self.assertEqual(got["verdict"], "review")
        self.assertIn("off label produces no card", got["why"])

    def test_it_does_not_raise_the_floor_to_compensate_either(self):
        """Raising a floor because a label fires on clean content is the trade recall-first refuses:
        it buys a shorter queue with misses. The label keeps its built-in floor, and floor None is
        how calibration.floor_for says so."""
        got = floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED, mode=floors.MODE_RECALL)
        self.assertIsNone(got["floor"])

    def test_no_budget_however_tight_turns_a_label_off(self):
        for b in (0.0001, 0.001, 0.5, 5.0):
            v = floors.solve_label("MALE_GENITALIA_EXPOSED", self.MEASURED,
                                   budget_per_1000=b, mode=floors.MODE_RECALL)
            self.assertNotEqual(v["verdict"], "off", b)

    def test_a_rate_alone_never_promotes_a_label_to_mask(self):
        """"mask" pre-decides a black box with nobody looking. A rate says the detector speaks more
        often on content that should provoke it; it cannot say any individual firing is right, which
        is exactly the distinction the judged half of this module exists to supply."""
        curve_ok = curve([(0.20, 1, 900, 100.0), (0.30, 0, 700, 78.0)])
        self.assertEqual(floors.solve_label("FEMALE_BREAST_EXPOSED", curve_ok)["verdict"], "mask")
        self.assertEqual(floors.solve_label("FEMALE_BREAST_EXPOSED", curve_ok,
                                            mode=floors.MODE_RECALL)["verdict"], "review")

    def test_the_budget_chooses_among_floors_that_give_nothing_up(self):
        """The budget may still buy a shorter queue — but only out of thresholds that keep every
        positive firing. Here 0.20 and 0.30 both keep 100%, and 0.30 is the cheaper of the two."""
        c = curve([(0.20, 900, 900, 100.0), (0.30, 40, 700, 100.0), (0.40, 10, 560, 62.0)])
        self.assertEqual(floors.recall_rate_floor(c, budget_per_1000=0.5)["threshold"], 0.30)

    def test_an_unaffordable_label_keeps_the_floor_that_keeps_everything(self):
        """"may never be the reason a label stops firing" — when no full-recall row is within budget,
        the review load is what it is. budget_floor returns None here and a None floor is how a label
        stops shipping."""
        c = curve([(0.20, 900, 900, 100.0), (0.30, 800, 700, 100.0), (0.40, 10, 560, 62.0)])
        self.assertIsNone(floors.budget_floor(c, budget_per_1000=0.5, max_floor=0.30))
        self.assertEqual(floors.recall_rate_floor(c, budget_per_1000=0.5,
                                                 max_floor=0.30)["threshold"], 0.20)


class RecallFirstJudgedTests(unittest.TestCase):
    """The judged floor, anchored on what it must not lose instead of on what it must not admit."""

    # FEMALE_BREAST_EXPOSED as judged: true 0.46-0.87 with three below 0.60, false 0.24-0.79.
    TRUE = [0.46, 0.49, 0.58] + [round(0.60 + 0.006 * i, 3) for i in range(44)]
    FALSE = [round(0.24 + 0.0036 * i, 3) for i in range(154)]
    ROWS = [(s, True) for s in TRUE] + [(s, False) for s in FALSE]
    TITLES = ["t%d" % i for i in range(14)]

    def test_the_floor_loses_no_judged_true_detection(self):
        """The one guarantee of the posture. 0.60 keeps 94% of these and the missing 6% are three
        real detections that became no card on any film scanned since."""
        j = floors.recall_floor_from_judged(self.ROWS)
        self.assertEqual(j["true_kept"], j["true_total"])
        self.assertEqual(j["recall"], 1.0)

    def test_the_floor_sits_below_the_lowest_judged_true_detection(self):
        """Headroom, because candidates are chosen highest-score-first: the lowest judged true score
        is an optimistic estimate of the lowest true score in the wild, so a floor placed exactly at
        it is calibrated to the sampling rather than to the detector."""
        j = floors.recall_floor_from_judged(self.ROWS)
        self.assertLess(j["threshold"], min(self.TRUE))
        self.assertEqual(j["headroom"], floors.RECALL_MARGIN)

    def test_it_reports_what_the_chosen_floor_admits_not_what_a_tighter_one_would(self):
        """A floor that reports the tighter row's false count understates its own review load, which
        is the number the owner is being asked to accept."""
        j = floors.recall_floor_from_judged(self.ROWS)
        at_floor = sum(1 for s in self.FALSE if s >= j["threshold"])
        self.assertEqual(j["false_admitted"], at_floor)

    def test_no_true_side_means_no_recall_first_floor_rather_than_a_confident_one(self):
        """With nothing to protect there is no recall-first floor. Inventing one from false positives
        alone would be the budget posture wearing this function's name."""
        self.assertIsNone(floors.recall_floor_from_judged([(0.4, False), (0.5, False)]))

    def test_overwhelming_judged_evidence_still_masks(self):
        """The posture makes mask rarer, not impossible: a label that keeps every true detection and
        admits nothing false at that floor has earned a pre-decided box."""
        rows = [(0.70 + 0.004 * i, True) for i in range(30)] + [(0.20 + 0.01 * i, False)
                                                                for i in range(20)]
        v = floors.judged_verdict("X", rows, ["a", "b", "c"], mode=floors.MODE_RECALL)
        self.assertEqual(v["verdict"], "mask")

    def test_a_label_that_cannot_separate_at_full_recall_is_review_not_mask(self):
        """FEMALE_BREAST_EXPOSED at the floor that keeps all 47 of its judged true detections admits
        74 of its 154 judged false ones, precision 0.39. That is a card, not a black box."""
        v = floors.judged_verdict("FEMALE_BREAST_EXPOSED", self.ROWS, self.TITLES,
                                  mode=floors.MODE_RECALL)
        self.assertEqual(v["verdict"], "review")
        self.assertLess(v["judged_floor"]["precision"], floors.RECALL_MASK_PRECISION)

    def test_zero_true_across_several_titles_does_NOT_turn_the_label_off(self):
        """The same evidence that earns "off" under the budget posture means something different
        here, because of HOW it was collected: every judgement was made on a whole frame at 640 px,
        and the person-crop tier that now runs has never been judged."""
        rows = [(0.3 + 0.01 * i, False) for i in range(32)]
        v = floors.judged_verdict("MALE_GENITALIA_EXPOSED", rows, ["a", "b", "c"],
                                  mode=floors.MODE_RECALL)
        self.assertEqual(v["verdict"], "review")
        self.assertIn("person-crop tier", v["why"])
        budget = floors.judged_verdict("MALE_GENITALIA_EXPOSED", rows, ["a", "b", "c"])
        self.assertEqual(budget["verdict"], "off")

    def test_support_needs_only_the_side_the_posture_protects(self):
        """A recall-first floor is placed below the lowest judged TRUE detection, so the false side
        cannot move it. Demanding both sides would leave the floor wherever the rate put it."""
        rows = [(0.8, True)] * 10 + [(0.3, False)] * 2
        self.assertFalse(floors.judged_support(rows, ["a", "b", "c"])["ok"])
        self.assertTrue(floors.judged_support(rows, ["a", "b", "c"],
                                              mode=floors.MODE_RECALL)["ok"])
        self.assertFalse(floors.judged_support([(0.3, False)] * 20, ["a", "b", "c"],
                                              mode=floors.MODE_RECALL)["ok"])


class RealJudgedStoreTests(unittest.TestCase):
    """Against engine/judged_labels.json itself — 363 detections judged by eye across 22 sets.

    This is the only frame-level ground truth in the project, it is checked into the repo, and until
    these tests existed nothing read it: the file had no reader at all and `floors` had no importer
    outside its own tests, so the repo could not reproduce the calibration it ships."""

    @classmethod
    def setUpClass(cls):
        with open(JUDGED_2026_09_24) as fh:
            store = json.load(fh)
        cls.by, cls.titles, cls.n = floors.judged_store_rows(store)

    def comparison(self):
        """Priced at the floor each label will ACTUALLY run at. A label whose verdict carries no floor
        of its own runs at the built-in one in nudity_labels.SCORE_FLOOR, so leaving the fallback out
        would silently drop MALE_GENITALIA_EXPOSED and FEMALE_GENITALIA_EXPOSED out of the review-load
        total — the two labels recall-first re-arms, and the entire cost of doing so."""
        return floors.mode_comparison(self.by, self.titles,
                                      labels=sorted(set(self.by) | {"ANUS_EXPOSED"}),
                                      floor_fallback=nudity_labels.score_floor)

    def test_the_store_is_the_one_these_numbers_were_measured_on(self):
        """A fixture that drifts from the measurement stops testing the finding it was built for —
        and this one is not a fixture, it is the evidence."""
        self.assertEqual(self.n, 363)
        self.assertEqual(sum(1 for rows in self.by.values() for _s, t in rows if t), 90)
        self.assertEqual(sum(len(rows) for rows in self.by.values()), 363)

    def test_recall_first_loses_none_of_the_90_judged_true_detections(self):
        """The guarantee, priced on real evidence: budget-first keeps 84 of 90 and turns two labels
        off; recall-first keeps 90 of 90 and turns nothing off. The six it recovers are three
        FEMALE_BREAST_EXPOSED detections below 0.60 and three BUTTOCKS_EXPOSED below 0.35."""
        rows = self.comparison()
        totals = floors.mode_totals(rows)
        self.assertEqual(totals[floors.MODE_RECALL]["true_lost"], 0)
        self.assertEqual(totals[floors.MODE_RECALL]["true_kept"], 90)
        self.assertEqual(totals[floors.MODE_BUDGET]["true_lost"], 6)
        self.assertEqual(totals[floors.MODE_BUDGET]["true_kept"], 84)

    def test_and_it_costs_what_it_costs(self):
        """The honest other half. On this evidence recall-first admits 183 of the 273 judged false
        detections against budget-first's 66 — 2.8x the review load — and the gain is six moments.
        The store cannot show the other side of the trade: every judgement was made on a whole frame
        at 640 px, so the person-crop tier's detections are not in it at all."""
        rows = self.comparison()
        totals = floors.mode_totals(rows)
        self.assertEqual(totals[floors.MODE_BUDGET]["false_admitted"], 66)
        self.assertEqual(totals[floors.MODE_RECALL]["false_admitted"], 183)

    def test_no_label_is_off_under_recall_first_and_two_are_under_budget(self):
        for mode, off in ((floors.MODE_BUDGET, 2), (floors.MODE_RECALL, 0)):
            sol = floors.solve_judged(self.by, self.titles, mode=mode)
            self.assertEqual(sum(1 for v in sol.values() if v["verdict"] == "off"), off, mode)

    def test_an_off_label_is_priced_as_losing_everything_not_as_admitting_nothing(self):
        """Regression: the comparison used to fill an off label's floor in from the built-in table,
        which credited "off" with admitting 52 false positives it will never see AND hid that it
        loses every true one. Off fires nothing at all."""
        rows = [r for r in self.comparison() if r["verdict"] == "off"]
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual((r["true_kept"], r["false_admitted"]), (0, 0), r["label"])
            self.assertEqual(r["true_lost"], r["true_total"], r["label"])
            self.assertIsNone(r["effective_floor"], r["label"])

    def test_the_live_mask_verdict_no_longer_survives_its_own_evidence(self):
        """FEMALE_BREAST_EXPOSED masks at 0.60 on Adam's machine, decided when 70 detections had been
        judged and 0.60 admitted none of the 23 false ones. With 154 judged false detections on that
        label, 0.60 admits 16 and precision is 0.73 — under MIN_JUDGED_PRECISION — so even the budget
        posture demotes it to review today. The calibration is stale against its own store, before
        anything is said about the detector."""
        v = floors.solve_judged(self.by, self.titles)["FEMALE_BREAST_EXPOSED"]
        self.assertEqual(v["verdict"], "review")
        self.assertEqual(v["floor"], 0.60)
        self.assertEqual(v["judged_floor"]["false_admitted"], 16)
        self.assertLess(v["judged_floor"]["precision"], floors.MIN_JUDGED_PRECISION)

    def test_a_label_nobody_has_judged_says_so_instead_of_being_absent(self):
        """ANUS_EXPOSED has never been judged. Silence and "measured and found nothing" are different
        claims, and calibration.entry reads silence as "keep the built-in floor" — a third claim."""
        sol = floors.solve_judged(self.by, self.titles, mode=floors.MODE_RECALL,
                                  labels=["ANUS_EXPOSED"])
        self.assertEqual(sol["ANUS_EXPOSED"]["verdict"], "unmeasured")
        self.assertIn("never judged", sol["ANUS_EXPOSED"]["why"])


class RecallFirstEdgeTests(unittest.TestCase):
    """The cases a posture is most likely to be wrong about: curves that do not look like the ones it
    was designed against."""

    def test_a_curve_measured_entirely_above_the_ceiling_does_not_crash(self):
        """Live-caught 2026-09-24. Every threshold above MAX_FLOOR is a real shape — a label only ever
        scanned at high floors — and the budget path answers it with "review" while the recall path
        raised AttributeError on a None row. A solver that crashes on an unfamiliar curve is worse than
        one that answers badly: the budget verdict for every OTHER label in the same solve is lost
        with it."""
        c = curve([(0.70, 10, 500, 100.0), (0.80, 0, 300, 60.0)])
        budget = floors.solve_label("X", c)
        recall = floors.solve_label("X", c, mode=floors.MODE_RECALL)
        self.assertEqual(recall["verdict"], "review")
        self.assertIsNone(recall["floor"])
        self.assertIn("ceiling", recall["why"])
        self.assertEqual(budget["verdict"], "review")

    def test_a_label_with_no_floor_still_fires_and_still_reviews(self):
        """floor None means "this module has no number", and calibration.floor_for answers with the
        built-in table. The one thing it must never mean is "off"."""
        c = curve([(0.70, 10, 500, 100.0)])
        sol = floors.solve({"X": c}, mode=floors.MODE_RECALL)
        self.assertEqual(floors.shipping_floors(sol), {})
        self.assertNotIn("X", [lb for lb, _w in floors.disabled(sol)])

    def test_every_fixture_in_this_file_survives_recall_mode(self):
        """A posture that raises on any real curve in the repo is not switchable. Cheap to assert over
        every measured fixture here at once, and it is what caught the ceiling crash."""
        fixtures = {"MGE": MaleGenitaliaTests.MEASURED, "FBE": BreastLabelTests.MEASURED}
        fixtures.update({"C%d" % i: c for i, c in enumerate(WholeSolutionTests.CURVES.values())})
        for name, c in fixtures.items():
            for mode in floors.MODES:
                v = floors.solve_label(name, c, mode=mode)
                self.assertIn(v["verdict"], ("off", "unmeasured", "review", "mask"), (name, mode))
                if mode == floors.MODE_RECALL:
                    self.assertNotEqual(v["verdict"], "off", name)


class CalibrationAuditTests(unittest.TestCase):
    """Does the calibration on disk still FOLLOW from the judged store?

    Nothing asked that question until this class existed. Every threshold in floors.py is consulted
    once, at derivation, and a calibration then outlives its evidence: the store grows every time
    somebody judges a sheet. The live file says FEMALE_BREAST_EXPOSED masks at 0.60, which was true of
    the 70 detections judged at the time and is false of the 363 judged now, and the only place that
    had ever been written down was a pull request body.

    THE FIXTURE IS THE REPO'S OWN STORE, and the calibration shapes are the live one plus single-field
    mutations of it. Two of the six finding kinds cannot be provoked by the live verdicts at all —
    nothing in it is off over true detections, and nothing masks a label with no true side — so those
    two are exercised by changing ONE verdict over the same real rows. That is what an audit is: the
    same evidence read against a different claim."""

    LIVE = {
        "FEMALE_BREAST_EXPOSED": {"verdict": "mask", "floor": 0.60},
        "BUTTOCKS_EXPOSED": {"verdict": "review", "floor": 0.35},
        "FEMALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None},
        "MALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None},
        "ANUS_EXPOSED": {"verdict": "unmeasured", "floor": None},
    }

    @classmethod
    def setUpClass(cls):
        with open(JUDGED_2026_09_24) as fh:
            store = json.load(fh)
        cls.by, cls.titles, cls.n = floors.judged_store_rows(store)

    def audit(self, entries, **kw):
        return floors.audit_verdicts(entries, self.by, self.titles, **kw)

    def kinds(self, findings):
        return sorted((f["label"], f["kind"], f["contradicts"]) for f in findings)

    def test_the_live_calibration_has_exactly_one_contradiction_and_it_is_the_mask(self):
        """MEASURED against engine/judged_labels.json under the posture the file itself records. The
        one thing the store REFUSES is the mask: 47 true / 154 false, precision 0.73 at 0.60, against
        the 0.95 a verdict that places a box unasked needs. The two recall findings are notes, not
        contradictions — budget-first concedes up to a tenth of the judged true detections by
        construction, and 0.93 and 0.94 are inside that."""
        got = self.audit(self.LIVE)
        self.assertEqual(self.kinds(got), [
            ("BUTTOCKS_EXPOSED", "recall", False),
            ("FEMALE_BREAST_EXPOSED", "precision", True),
            ("FEMALE_BREAST_EXPOSED", "recall", False),
        ])
        bad = [f for f in got if f["contradicts"]][0]
        self.assertIn("precision 0.73", bad["detail"])
        self.assertIn("0.95", bad["detail"])

    def test_the_same_file_read_as_recall_first_contradicts_three_times(self):
        """The posture is not decoration. Recall-first promises 1.00, so the six judged true detections
        the live floors sit above stop being a conceded cost and become the thing the posture exists to
        prevent; and mask needs 0.98 rather than 0.95. Auditing against the recorded posture rather
        than a preferred one is why this is an audit and not an argument."""
        got = self.audit(self.LIVE, mode=floors.MODE_RECALL)
        self.assertEqual(self.kinds(got), [
            ("BUTTOCKS_EXPOSED", "recall", True),
            ("FEMALE_BREAST_EXPOSED", "precision", True),
            ("FEMALE_BREAST_EXPOSED", "recall", True),
        ])
        self.assertIn("1.00 this posture promises",
                      [f["detail"] for f in got if f["kind"] == "recall"][0])

    def test_a_calibration_re_derived_right_now_under_recall_first_audits_clean(self):
        """THE TEST THAT KEEPS THIS FROM BEING A RE-DERIVATION DIFF. An audit that fires on every
        calibration is an audit nobody reads. Solve the store's own evidence under recall-first, audit
        the result against the same store, and there is nothing to say — no contradiction and no note,
        because that posture gives nothing up."""
        sol = floors.solve_judged(self.by, self.titles, mode=floors.MODE_RECALL)
        ents = {lb: {"verdict": v["verdict"], "floor": v["floor"]} for lb, v in sol.items()}
        self.assertEqual(self.audit(ents, mode=floors.MODE_RECALL), [])
        self.assertIn("still follows", floors.format_audit([]))

    def test_re_derived_under_budget_first_still_concedes_and_says_which_labels(self):
        """The other half of the same point, and the reason `contradicts` is a separate field from
        "there is a finding". Budget-first solved on today's store contradicts nothing — but it still
        runs above six judged true detections, and that is worth printing. A tool that reported only
        contradictions would call this file silent while six regions cannot become cards."""
        sol = floors.solve_judged(self.by, self.titles)
        ents = {lb: {"verdict": v["verdict"], "floor": v["floor"]} for lb, v in sol.items()}
        got = self.audit(ents)
        self.assertTrue(got)
        self.assertEqual([f for f in got if f["contradicts"]], [])
        self.assertEqual(sorted(f["kind"] for f in got), ["recall", "recall"])

    def test_an_off_label_with_a_single_judged_true_detection_contradicts(self):
        """NO SUPPORT THRESHOLD, deliberately, and this is the asymmetry the whole module turns on.
        An off label produces no moment at all, so one true detection is already a region that would
        not become a card, could not be reviewed, and that nobody would ever find out about. Demanding
        eight of them first would mean the tool stays quiet about the first seven misses."""
        got = floors.audit_verdicts({"X": {"verdict": "off", "floor": None}},
                                    {"X": [(0.9, True)]}, {"X": ["one film"]})
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["kind"], got[0]["contradicts"]), ("off_with_evidence", True))

    def test_the_live_off_verdicts_are_not_flagged_because_the_store_backs_them(self):
        """FEMALE_GENITALIA_EXPOSED and MALE_GENITALIA_EXPOSED are off on 0 true out of 30 and 32
        judged. The audit must say nothing about them: they are the two verdicts in the file with the
        most evidence behind them, and flagging every off label would make the one that matters
        invisible."""
        got = self.audit(self.LIVE)
        self.assertEqual([f for f in got if f["verdict"] == "off"], [])

    def test_turning_the_best_measured_label_off_is_caught_on_its_real_rows(self):
        """Same 47 judged true detections, one verdict changed. The finding names the label, the
        verdict and what the store holds, which is what makes it actionable without opening the store."""
        got = self.audit(dict(self.LIVE, FEMALE_BREAST_EXPOSED={"verdict": "off", "floor": None}))
        hit = [f for f in got if f["kind"] == "off_with_evidence"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["label"], "FEMALE_BREAST_EXPOSED")
        self.assertTrue(hit[0]["contradicts"])
        self.assertIn("47 judged TRUE", hit[0]["detail"])
        self.assertIn("14 title(s)", hit[0]["detail"])

    def test_a_mask_verdict_on_a_label_that_has_never_once_been_right_is_caught(self):
        """The hole the precision test cannot reach, on real rows. MALE_GENITALIA_EXPOSED has 0 true
        out of 32 judged across 8 titles, so precision at any floor is 0.00 or undefined AND
        judged_support refuses it for want of a true side — which means the precision branch never
        fires and a mask verdict on it would have audited clean. This is MIN_JUDGED_FALSE_FOR_OFF's
        evidence read back the other way."""
        got = self.audit(dict(self.LIVE, MALE_GENITALIA_EXPOSED={"verdict": "mask", "floor": 0.36}))
        hit = [f for f in got if f["kind"] == "mask_never_right"]
        self.assertEqual([f["label"] for f in hit], ["MALE_GENITALIA_EXPOSED"])
        self.assertTrue(hit[0]["contradicts"])
        self.assertIn("not one of the 32", hit[0]["detail"])

    def test_an_unmeasured_verdict_over_a_hundred_judged_detections_contradicts(self):
        """"Unmeasured" is the claim that nothing can be said. BUTTOCKS_EXPOSED has 43 true and 57
        false across 11 titles; something can be said."""
        got = self.audit(dict(self.LIVE, BUTTOCKS_EXPOSED={"verdict": "unmeasured", "floor": None}))
        hit = [f for f in got if f["kind"] == "unmeasured_with_evidence"]
        self.assertEqual([f["label"] for f in hit], ["BUTTOCKS_EXPOSED"])
        self.assertTrue(hit[0]["contradicts"])

    def test_a_label_the_calibration_never_mentions_is_reported_not_ignored(self):
        """calibration.entry reads silence as "keep the built-in floor" — a real verdict nobody chose.
        Not a contradiction: the built-in floor may well be fine. But an unmentioned label with a
        hundred judgements behind it is the cheapest floor in the project to place, and the store
        knowing more than the calibration is exactly the drift this section watches for."""
        got = self.audit({"FEMALE_BREAST_EXPOSED": {"verdict": "review", "floor": 0.40}})
        hit = [f for f in got if f["kind"] == "absent_with_evidence"]
        self.assertEqual([f["label"] for f in hit], ["BUTTOCKS_EXPOSED"])
        self.assertFalse(hit[0]["contradicts"])
        self.assertIsNone(hit[0]["verdict"])

    def test_thin_evidence_does_not_get_to_call_a_mask_verdict_wrong(self):
        """The mirror of the no-threshold rule above, and it is not inconsistent with it: a wrong-box
        finding is recoverable in review, so it can afford to wait for evidence, while a miss cannot.
        Calling a mask verdict wrong on four judgements from one film would be the same sin as deriving
        it from four."""
        thin = {"X": [(0.9, True), (0.8, True), (0.7, False), (0.65, False)]}
        got = floors.audit_verdicts({"X": {"verdict": "mask", "floor": 0.60}}, thin,
                                    {"X": ["one film"] * 4})
        self.assertEqual([f for f in got if f["kind"] == "precision"], [])

    def test_but_one_judged_true_detection_below_the_floor_is_reported_at_once(self):
        """Same thin store, the other kind of finding. This is a region that will not become a card,
        and it is not waiting for a quorum."""
        got = floors.audit_verdicts({"X": {"verdict": "review", "floor": 0.50}},
                                    {"X": [(0.30, True)]}, {"X": ["one film"]})
        self.assertEqual([(f["kind"], f["contradicts"]) for f in got], [("recall", True)])

    def test_a_label_nobody_has_judged_produces_nothing_either_way(self):
        """ANUS_EXPOSED is in the live calibration and not in the store. An audit with no evidence must
        say nothing at all rather than guess in either direction."""
        got = self.audit({"ANUS_EXPOSED": {"verdict": "unmeasured", "floor": None},
                          "NOT_A_LABEL": {"verdict": "mask", "floor": 0.5}})
        self.assertEqual([f["label"] for f in got if f["label"] in
                          ("ANUS_EXPOSED", "NOT_A_LABEL")], [])

    def test_every_finding_carries_the_full_shape_and_a_declared_kind(self):
        """The dashboard poll and preflight both key off `kind`, so an undeclared one is a row that
        neither can classify — and preflight's severity split is a lookup on exactly this field."""
        every = (self.audit(self.LIVE) + self.audit(self.LIVE, mode=floors.MODE_RECALL)
                 + self.audit(dict(self.LIVE, FEMALE_BREAST_EXPOSED={"verdict": "off"}))
                 + self.audit(dict(self.LIVE, MALE_GENITALIA_EXPOSED={"verdict": "mask",
                                                                      "floor": 0.36}))
                 + self.audit(dict(self.LIVE, BUTTOCKS_EXPOSED={"verdict": "unmeasured"}))
                 + self.audit({}))
        self.assertTrue(every)
        for f in every:
            self.assertEqual(sorted(f), ["contradicts", "detail", "floor", "kind", "label",
                                         "verdict"])
            self.assertIn(f["kind"], floors.AUDIT_KINDS, f)
            self.assertIsInstance(f["contradicts"], bool)
            self.assertTrue(f["detail"])

    def test_an_empty_calibration_and_an_empty_store_are_not_an_exception(self):
        """This runs on the /api/state poll path. A crash there is a 500 forty times a minute."""
        self.assertEqual(floors.audit_verdicts(None, None, None), [])
        self.assertEqual(floors.audit_verdicts({}, {}, {}), [])
        self.assertEqual(self.audit({}), self.audit({}))

    def test_an_unknown_posture_raises_rather_than_auditing_against_the_wrong_promises(self):
        """A typo in the mode key would otherwise silently audit a recall-first file against
        budget-first's 0.90, which is the one comparison that makes a miss look acceptable."""
        with self.assertRaises(ValueError):
            self.audit(self.LIVE, mode="strict")

    def test_the_text_leads_with_the_contradictions(self):
        """A reader scanning the top of the panel must see what is wrong, not what is merely worth
        knowing. Sorted on `contradicts` first, label second — never on discovery order, which is
        alphabetical by label and would bury the mask verdict under a note."""
        text = floors.format_audit(self.audit(self.LIVE))
        lines = text.split("\n")
        self.assertTrue(lines[0].startswith("DISAGREES"), lines[0])
        self.assertIn("FEMALE_BREAST_EXPOSED MASKS", lines[0])
        self.assertEqual([l.startswith("note") for l in lines[1:]], [True, True])


class AuditCliTests(unittest.TestCase):
    """`python3 engine/floors.py --audit <calibration>`, which is how the question gets asked about a
    file that is not in ~/.discretion — the one you are about to deploy, on a machine that has none.

    The exit code is the point of having it at all: 1 when the store refuses a verdict, so a deploy
    script or an agent can gate on it without parsing prose."""

    LIVE = CalibrationAuditTests.LIVE

    def setUp(self):
        import shutil
        import tempfile
        import calibration
        self.calibration = calibration
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def run_audit(self, labels, mode="budget", raw=None):
        import contextlib
        import io as _io
        import os
        path = os.path.join(self.d, "calibration.json")
        if raw is not None:
            with open(path, "w") as fh:
                fh.write(raw)
        else:
            self.calibration.save({"schema": self.calibration.SCHEMA_VERSION, "source": "t",
                                   "judged_total": 363, "mode": mode, "labels": labels}, path)
        buf = _io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = floors.main(["--audit", path])
        return rc, buf.getvalue()

    def test_a_contradicted_verdict_exits_1_and_names_itself(self):
        rc, out = self.run_audit(self.LIVE)
        self.assertEqual(rc, 1)
        self.assertIn("DISAGREES FEMALE_BREAST_EXPOSED MASKS at 0.60", out)
        self.assertIn("budget posture", out)

    def test_a_calibration_that_still_follows_exits_0(self):
        """A gate that can only fail is not a gate. Solved from the same store under recall-first, so
        this is the repo's own evidence agreeing with itself."""
        with open(floors.DEFAULT_JUDGED) as fh:
            by, titles, _n = floors.judged_store_rows(json.load(fh))
        sol = floors.solve_judged(by, titles, mode=floors.MODE_RECALL)
        rc, out = self.run_audit({lb: {"verdict": v["verdict"], "floor": v["floor"]}
                                  for lb, v in sol.items()}, mode=floors.MODE_RECALL)
        self.assertEqual(rc, 0)
        self.assertIn("still follows from the judged store", out)

    def test_a_note_that_is_not_a_contradiction_does_not_fail_the_exit_code(self):
        """Budget-first concedes recall by construction. Exiting 1 on a file behaving exactly as its
        posture promises would make the gate unusable and it would be switched off."""
        with open(floors.DEFAULT_JUDGED) as fh:
            by, titles, _n = floors.judged_store_rows(json.load(fh))
        sol = floors.solve_judged(by, titles)
        rc, out = self.run_audit({lb: {"verdict": v["verdict"], "floor": v["floor"]}
                                  for lb, v in sol.items()})
        self.assertEqual(rc, 0)
        self.assertIn("note", out)

    def test_an_unreadable_calibration_exits_1_rather_than_reporting_it_clean(self):
        rc, out = self.run_audit(None, raw="{ not json")
        self.assertEqual(rc, 1)
        self.assertIn("cannot audit", out)
