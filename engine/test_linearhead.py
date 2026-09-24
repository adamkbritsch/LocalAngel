"""The probe head. Determinism is a tested property here, not a hope — a probe that retrains to a
different answer on the same data cannot be compared against yesterday's measurement, which is the
entire purpose of the harness it feeds."""

import os
import shutil
import tempfile
import unittest

import numpy as np

import linearhead


def _separable(n=200, d=32, margin=0.6):
    """Two clusters on the unit sphere, deterministically constructed (no RNG anywhere in here)."""
    idx = np.arange(n)
    X = np.zeros((n, d))
    # a deterministic spread of directions, half pushed along +e0 and half along -e0
    for i in range(n):
        X[i, (i % (d - 1)) + 1] = 1.0
        X[i, 0] = margin if i % 2 == 0 else -margin
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    y = (idx % 2 == 0).astype(float)
    return X, y


class SigmoidTests(unittest.TestCase):
    def test_it_does_not_overflow_on_large_magnitudes(self):
        z = np.array([-1e4, -50.0, 0.0, 50.0, 1e4])
        p = linearhead.sigmoid(z)
        self.assertTrue(np.all(np.isfinite(p)))
        self.assertAlmostEqual(p[2], 0.5, places=9)
        self.assertGreater(p[-1], 0.999999)
        self.assertLess(p[0], 1e-9)


class FitTests(unittest.TestCase):
    def test_a_separable_problem_is_learned(self):
        X, y = _separable()
        h = linearhead.fit(X, y)
        s = linearhead.score(h, X)
        self.assertGreater(linearhead.auc(s, y), 0.99)

    def test_training_is_deterministic(self):
        X, y = _separable()
        a = linearhead.fit(X, y)
        b = linearhead.fit(X, y)
        self.assertEqual(a["w"], b["w"])
        self.assertEqual(a["b"], b["b"])

    def test_it_records_what_it_was_trained_on(self):
        X, y = _separable(n=40)
        h = linearhead.fit(X, y)
        self.assertEqual(h["n"], 40)
        self.assertEqual(h["positives"], 20)
        self.assertEqual(h["dim"], X.shape[1])

    def test_the_intercept_learns_the_class_prior_and_is_not_shrunk(self):
        """With a handful of positives against many negatives the prior lives almost entirely in the
        intercept, so shrinking it would quietly assume balanced classes.

        Tested on featureless input — all-zero rows — where the only thing that CAN be fitted is the
        intercept, so it must converge on the log-odds of the prior. 10% positives is
        log(0.1/0.9) = -2.197."""
        X = np.zeros((200, 8))
        y = np.zeros(200)
        y[:20] = 1.0
        h = linearhead.fit(X, y, l2=1.0, iters=20000)
        self.assertAlmostEqual(h["b"], float(np.log(0.1 / 0.9)), places=2)
        self.assertTrue(all(abs(v) < 1e-9 for v in h["w"]), "no features means no weights")

    def test_the_intercept_gradient_carries_no_l2_term(self):
        import inspect
        src = inspect.getsource(linearhead.fit)
        self.assertIn("gw = X.T @ err / n + l2 * w / n", src)
        self.assertIn("gb = float(err.mean())", src)

    def test_a_huge_l2_does_not_diverge_to_nan(self):
        """An l2 of 1e6 at the default step produced nan weights, and a head with a nan weight scores
        every frame as nan — which compares false against every threshold, i.e. a detector that
        silently finds nothing. The step is now bounded by the problem's own Lipschitz constant."""
        X, y = _separable(n=200)
        h = linearhead.fit(X, y, l2=1e6)
        self.assertFalse(h["diverged"])
        self.assertTrue(all(np.isfinite(v) for v in h["w"]))
        self.assertTrue(np.all(np.isfinite(linearhead.score(h, X))))

    def test_the_step_is_never_larger_than_the_safe_bound(self):
        X, y = _separable(n=100)
        h = linearhead.fit(X, y, l2=10.0, lr=1000.0)
        self.assertLessEqual(h["step"], 1.0 / (0.25 + 10.0 / 100))

    def test_the_default_step_is_the_safe_bound_itself(self):
        X, y = _separable(n=100)
        h = linearhead.fit(X, y, l2=1.0)
        self.assertAlmostEqual(h["step"], 1.0 / (0.25 + 1.0 / 100), places=9)

    def test_a_single_class_still_trains_without_error(self):
        X, y = _separable(n=20)
        y[:] = 0.0
        h = linearhead.fit(X, y)
        self.assertEqual(h["positives"], 0)
        self.assertTrue(np.all(np.isfinite(linearhead.score(h, X))))


class AucTests(unittest.TestCase):
    def test_perfect_separation_is_one(self):
        self.assertEqual(linearhead.auc([0.1, 0.2, 0.8, 0.9], [0, 0, 1, 1]), 1.0)

    def test_reversed_separation_is_zero(self):
        self.assertEqual(linearhead.auc([0.9, 0.8, 0.2, 0.1], [0, 0, 1, 1]), 0.0)

    def test_a_constant_score_is_exactly_chance_not_one(self):
        """Without averaging tied ranks a constant-score probe scores 1.0 — a broken detector
        reporting perfect discrimination, which is the worst possible failure for a harness."""
        self.assertAlmostEqual(linearhead.auc([0.5] * 6, [0, 1, 0, 1, 0, 1]), 0.5, places=9)

    def test_one_class_only_is_none_not_a_half(self):
        """"There were no positives" and "the probe is at chance" are different facts."""
        self.assertIsNone(linearhead.auc([0.1, 0.2, 0.3], [0, 0, 0]))
        self.assertIsNone(linearhead.auc([0.1, 0.2, 0.3], [1, 1, 1]))


class FoldTests(unittest.TestCase):
    def test_folds_partition_every_index_exactly_once(self):
        fs = linearhead.folds(23, 5)
        flat = sorted(i for f in fs for i in f)
        self.assertEqual(flat, list(range(23)))
        self.assertEqual(len(fs), 5)

    def test_folds_are_deterministic(self):
        self.assertEqual(linearhead.folds(50, 5), linearhead.folds(50, 5))

    def test_cross_validation_reports_per_fold_and_a_mean(self):
        X, y = _separable(n=100)
        mean, per = linearhead.cross_val_auc(X, y, k=5)
        self.assertEqual(len(per), 5)
        self.assertGreater(mean, 0.9)

    def test_a_fold_with_one_class_is_none_rather_than_counted(self):
        X, y = _separable(n=10)
        y[:] = 0.0
        y[0] = 1.0        # fold 0 holds the only positive; training folds then have none
        mean, per = linearhead.cross_val_auc(X, y, k=5)
        self.assertIn(None, per)


class ThresholdTests(unittest.TestCase):
    SCORES = [0.95, 0.80, 0.60, 0.55, 0.40, 0.30, 0.20, 0.10]
    Y = [1, 1, 0, 1, 0, 1, 0, 0]

    def test_it_returns_the_HIGHEST_threshold_meeting_the_recall_target(self):
        """Among thresholds that meet the requirement, the one admitting the fewest negatives is the
        one to ship. Recall is the constraint; precision is what gets optimised under it."""
        t = linearhead.threshold_for_recall(self.SCORES, self.Y, 0.50)
        self.assertEqual(t, 0.80)
        p, r, _k = linearhead.precision_at(self.SCORES, self.Y, t)
        self.assertEqual(r, 0.5)
        self.assertEqual(p, 1.0)

    def test_full_recall_reaches_the_lowest_positive(self):
        t = linearhead.threshold_for_recall(self.SCORES, self.Y, 1.0)
        self.assertEqual(t, 0.30)
        _p, r, _k = linearhead.precision_at(self.SCORES, self.Y, t)
        self.assertEqual(r, 1.0)

    def test_no_positives_has_no_threshold(self):
        self.assertIsNone(linearhead.threshold_for_recall([0.1, 0.2], [0, 0], 0.9))

    def test_precision_at_an_impossible_threshold_is_none_not_zero(self):
        p, _r, kept = linearhead.precision_at(self.SCORES, self.Y, 1.5)
        self.assertIsNone(p)
        self.assertEqual(kept, 0)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip(self):
        X, y = _separable(n=40)
        h = linearhead.fit(X, y)
        p = os.path.join(self.tmp, "gore.json")
        linearhead.save(h, p)
        back, why = linearhead.load(p)
        self.assertEqual(why, "loaded")
        np.testing.assert_allclose(linearhead.score(back, X), linearhead.score(h, X))

    def test_a_weightless_head_is_refused(self):
        p = os.path.join(self.tmp, "empty.json")
        linearhead.save({"w": [], "b": 0.0}, p)
        self.assertIsNone(linearhead.load(p)[0])

    def test_a_truncated_head_is_refused(self):
        p = os.path.join(self.tmp, "bad.json")
        with open(p, "w") as f:
            f.write('{"w": [1.0, 2.0')
        self.assertIsNone(linearhead.load(p)[0])

    def test_saving_is_atomic(self):
        import inspect
        self.assertIn("os.replace", inspect.getsource(linearhead.save))



class GroupedFoldTests(unittest.TestCase):
    """Holding out whole FILMS is the only split that answers the question being asked. A random
    frame split lets a probe score near-perfectly by learning which film a frame came from."""

    def test_no_group_is_split_across_folds(self):
        groups = ["a"] * 10 + ["b"] * 10 + ["c"] * 5
        folds = linearhead.grouped_folds(groups, 3)
        for f in folds:
            self.assertLessEqual(len({groups[i] for i in f}), len(set(groups)))
        # every group lives in exactly one fold
        where = {}
        for fi, f in enumerate(folds):
            for i in f:
                where.setdefault(groups[i], set()).add(fi)
        for g, fs in where.items():
            self.assertEqual(len(fs), 1, "group %s was split across folds %s" % (g, fs))

    def test_every_row_is_used_exactly_once(self):
        groups = ["a", "b", "c", "a", "b", "c", "d"]
        flat = sorted(i for f in linearhead.grouped_folds(groups, 3) for i in f)
        self.assertEqual(flat, list(range(len(groups))))

    def test_folds_are_deterministic(self):
        groups = ["x", "y", "z", "x", "y"]
        self.assertEqual(linearhead.grouped_folds(groups, 2),
                         linearhead.grouped_folds(groups, 2))

    def test_a_single_group_puts_everything_in_one_fold(self):
        folds = linearhead.grouped_folds(["only"] * 6, 3)
        self.assertEqual(sorted(len(f) for f in folds), [0, 0, 6])

    def test_grouped_validation_names_what_it_held_out(self):
        """A reader has to see WHICH films the number was measured against: an AUC from a fold that
        held out only clean titles is not the same claim as one from a mixed fold."""
        X, y = _separable(n=40)
        groups = ["film%d" % (i % 4) for i in range(40)]
        mean, per, held = linearhead.grouped_cross_val_auc(X, y, groups, k=2)
        self.assertEqual(len(per), 2)
        self.assertEqual(len(held), 2)
        self.assertTrue(all(isinstance(h, list) for h in held))
        self.assertEqual(sorted(g for h in held for g in h),
                         ["film0", "film1", "film2", "film3"])

    def test_a_fold_whose_test_side_has_one_class_is_none(self):
        X, y = _separable(n=20)
        y[:] = 0.0
        y[:5] = 1.0                       # all positives in the first group
        groups = ["a"] * 10 + ["b"] * 10
        mean, per, _held = linearhead.grouped_cross_val_auc(X, y, groups, k=2)
        self.assertIn(None, per)

    def test_a_grouped_split_scores_lower_than_a_random_one_when_the_signal_is_the_group(self):
        """The demonstration. Features that encode only WHICH group a row came from give a perfect
        random-split AUC and chance-level grouped AUC — which is exactly the trap."""
        d = 8
        rows, y, groups = [], [], []
        for g in range(4):
            for _ in range(12):
                v = np.zeros(d)
                v[g] = 1.0                      # the feature IS the group identity
                rows.append(v)
                y.append(1.0 if g < 2 else 0.0)  # label correlates with group, not with anything else
                groups.append("g%d" % g)
        X = np.vstack(rows)
        y = np.array(y)
        random_auc, _per = linearhead.cross_val_auc(X, y, k=4)
        grouped_auc, _p, _h = linearhead.grouped_cross_val_auc(X, y, groups, k=4)
        self.assertGreater(random_auc, 0.9)
        self.assertTrue(grouped_auc is None or grouped_auc < 0.7,
                        "grouped AUC %s should expose a group-identity shortcut" % grouped_auc)



class StratifiedGroupedFoldTests(unittest.TestCase):
    """Plain round-robin over groups left three of four folds single-class on the first real run, so
    the reported AUC came from ONE fold while looking like it came from four."""

    def _setup(self, n_clean=7, n_pos=3, rows=6):
        groups, y = [], []
        for i in range(n_clean):
            groups += ["clean%d" % i] * rows
            y += [0.0] * rows
        for i in range(n_pos):
            groups += ["pos%d" % i] * rows
            y += [1.0] * rows
        return groups, np.array(y)

    def test_every_fold_that_can_be_mixed_is_mixed(self):
        groups, y = self._setup()
        folds = linearhead.stratified_grouped_folds(groups, y, 3)
        for f in folds:
            self.assertEqual(len({y[i] for i in f}), 2,
                             "a fold's test side must carry both classes when there are enough groups")

    def test_it_still_never_splits_a_group(self):
        groups, y = self._setup()
        where = {}
        for fi, f in enumerate(linearhead.stratified_grouped_folds(groups, y, 3)):
            for i in f:
                where.setdefault(groups[i], set()).add(fi)
        for g, fs in where.items():
            self.assertEqual(len(fs), 1, g)

    def test_every_row_is_used_exactly_once(self):
        groups, y = self._setup()
        flat = sorted(i for f in linearhead.stratified_grouped_folds(groups, y, 4) for i in f)
        self.assertEqual(flat, list(range(len(groups))))

    def test_it_is_deterministic(self):
        groups, y = self._setup()
        self.assertEqual(linearhead.stratified_grouped_folds(groups, y, 3),
                         linearhead.stratified_grouped_folds(groups, y, 3))

    def test_the_real_shape_that_broke_gives_usable_folds(self):
        """Seven clean titles and three positive ones: the plain split produced three unusable folds,
        the stratified one produces three usable ones."""
        groups, y = self._setup(7, 3)
        plain = linearhead.grouped_folds(groups, 4)
        strat = linearhead.stratified_grouped_folds(groups, y, 3)
        plain_bad = sum(1 for f in plain if len({y[i] for i in f}) < 2)
        strat_bad = sum(1 for f in strat if len({y[i] for i in f}) < 2)
        self.assertGreater(plain_bad, 0)
        self.assertEqual(strat_bad, 0)

    def test_more_folds_than_minority_groups_still_works(self):
        """With three positive titles and five folds, two folds cannot be mixed — and that must be a
        degraded result, not a crash."""
        groups, y = self._setup(7, 3)
        folds = linearhead.stratified_grouped_folds(groups, y, 5)
        self.assertEqual(sorted(i for f in folds for i in f), list(range(len(groups))))

    def test_a_group_with_mixed_rows_is_assigned_by_majority(self):
        groups = ["m"] * 5
        y = np.array([1.0, 1.0, 1.0, 0.0, 0.0])
        folds = linearhead.stratified_grouped_folds(groups, y, 2)
        self.assertEqual(sorted(i for f in folds for i in f), [0, 1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
