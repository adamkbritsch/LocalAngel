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


if __name__ == "__main__":
    unittest.main()
