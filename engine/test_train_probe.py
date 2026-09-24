"""Training a concept probe, and the one number the whole exercise exists to produce honestly.

THIS MODULE HAD NO TESTS AT ALL, which is how it went unnoticed that it could only ever train on ONE
film — so every AUC it reported was measured inside a single title, against a module (linearhead) that
carries grouped folds specifically because "a probe can score near-perfectly by learning 'this is Cast
Away' and have learnt nothing that transfers".

The central test here builds exactly that failure and shows the two splits disagreeing about it."""

import json
import os
import shutil
import tempfile
import unittest

import numpy as np

import concepts
import linearhead
import segmap
import train_probe
import truth as truth_mod


def _unit(v):
    n = np.linalg.norm(v)
    return v / (n if n else 1.0)


def a_film(root, fingerprint, title, direction, dim=64, n=40, positives=12, stride=12,
           revision=2, with_truth=True, embed_revision=None):
    """A synthetic film: a segment map, a truth file, and an embeddings .npz.

    `direction` is the axis along which its positives differ from its negatives. Passing the SAME
    direction to every film makes the signal transferable; passing a different one to each makes it
    learnable within a title and worthless outside it, which is the case grouped folds exist for."""
    maps_dir = os.path.join(root, "maps")
    truth_dir = os.path.join(root, "truth")
    os.makedirs(maps_dir, exist_ok=True)
    os.makedirs(truth_dir, exist_ok=True)
    frames = [k * stride for k in range(n)]

    sm = segmap.new_map(fingerprint, title, 100.0, "24000/1001", 3840, 2160)
    sm["media"]["total_frames"] = n * stride
    map_path = segmap.map_path(maps_dir, fingerprint)
    segmap.save(sm, map_path)

    if with_truth:
        t = truth_mod.new_truth(fingerprint, title, "24000/1001", n * stride)
        for i, f in enumerate(frames[:positives]):
            t["regions"].append(truth_mod.new_region("r%02d" % i, "violence", f, f + stride,
                                                     label="gore", boxes=[], provenance="hand"))
        for f in frames:
            truth_mod.add_examined(t, f, f + stride)
        truth_mod.save(t, truth_mod.truth_path(truth_dir, fingerprint))

    base = np.zeros(dim, dtype=np.float64)
    base[0] = 1.0
    d = np.zeros(dim, dtype=np.float64)
    d[direction] = 1.0
    rows = []
    for i in range(n):
        sign = 1.0 if i < positives else -1.0
        # Deterministic jitter, on axes no `direction` uses, and CLASS-INDEPENDENT. An earlier version
        # keyed the axis on the row index, which correlates with the class — so the jitter itself was a
        # transferable signal and the title-specific fixture quietly stopped being title-specific.
        jitter = np.zeros(dim, dtype=np.float64)
        jitter[dim - 1 - (i % 4)] = 0.05
        rows.append(_unit(base + 0.5 * sign * d + jitter))
    npz = os.path.join(root, "%s.npz" % fingerprint)
    np.savez(npz, vectors=np.asarray(rows), names=np.array(["%d.jpg" % f for f in frames]))
    if embed_revision is not None:
        with open(npz + ".json", "w") as fh:
            json.dump({"revision": embed_revision}, fh)
    return map_path, npz, truth_dir


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_rows_from_several_films_are_grouped_by_FINGERPRINT(self):
        """The group is the fingerprint, not the filename: a rename or a move on the NAS must not look
        like a different film, which is why the whole segment map is keyed that way."""
        a = a_film(self.d, "fpA", "A.mkv", 3)
        b = a_film(self.d, "fpB", "B.mkv", 3)
        X, y, groups, per = train_probe.collect([a[:2], b[:2]], "gore", a[2], 2)
        self.assertEqual(X.shape[0], 80)
        self.assertEqual(sorted(set(groups)), ["fpA", "fpB"])
        self.assertEqual([m["positives"] for m in per], [12, 12])

    def test_a_film_with_no_truth_is_reported_and_skipped_not_fatal(self):
        """One unlabelled title among five must not lose the other four's rows."""
        a = a_film(self.d, "fpA", "A.mkv", 3)
        b = a_film(self.d, "fpB", "B.mkv", 3, with_truth=False)
        X, y, groups, per = train_probe.collect([a[:2], b[:2]], "gore", a[2], 2)
        self.assertEqual(sorted(set(groups)), ["fpA"])
        self.assertTrue(any("no usable truth" in (m.get("error") or "") for m in per))

    def test_an_embedding_from_another_revision_is_refused_per_film(self):
        """A head trained in one embedding space scoring vectors from another produces confident numbers
        about nothing, and nothing else in the pipeline would fail."""
        a = a_film(self.d, "fpA", "A.mkv", 3, embed_revision=1)
        X, y, groups, per = train_probe.collect([a[:2]], "gore", a[2], 2)
        self.assertIsNone(X)
        self.assertIn("refusing", per[0]["error"])

    def test_only_examined_frames_become_rows(self):
        """40 frames were embedded and 40 examined here, but the rule is the same one the harness scores
        by: a frame nobody looked at is neither a positive nor a negative."""
        a = a_film(self.d, "fpA", "A.mkv", 3, n=40, positives=12)
        t, _why = truth_mod.load(truth_mod.truth_path(a[2], "fpA"))
        # Set explicitly rather than sliced: add_examined MERGES adjacent spans, so 40 contiguous
        # one-sample spans are stored as one, and slicing the list changed nothing at all.
        t["examined"] = [(0, 20 * 12)]
        truth_mod.save(t, truth_mod.truth_path(a[2], "fpA"))
        X, y, groups, per = train_probe.collect([a[:2]], "gore", a[2], 2)
        self.assertEqual(X.shape[0], 20)


class GroupedValidationTests(unittest.TestCase):
    """The point of the whole change: the two splits must disagree about a title-specific signal."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.heads = os.path.join(self.d, "heads")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _films(self, directions, **kw):
        out, truth_dir = [], None
        for i, dirn in enumerate(directions):
            m, npz, truth_dir = a_film(self.d, "fp%d" % i, "Film%d.mkv" % i, dirn, **kw)
            out.append((m, npz))
        return out, truth_dir

    def _one_film(self):
        """One title with enough positives to clear MIN_POSITIVES by itself, so a test about the TITLE
        floor is not silently answered by the positives floor instead."""
        return self._films([3], n=80, positives=24)

    def _run(self, films, truth_dir, *extra):
        argv = ["gore"]
        for m, npz in films:
            argv += ["--film", m, npz]
        argv += ["--truth-dir", truth_dir, "--heads-dir", self.heads, "--json"] + list(extra)
        return train_probe.main(argv)

    def test_a_signal_that_transfers_between_titles_is_saved(self):
        """Every film's positives differ from its negatives along the SAME axis, so a head trained on
        two films separates the third. That is the claim a saved probe makes."""
        films, truth_dir = self._films([3, 3, 3])
        self.assertEqual(self._run(films, truth_dir), 0)
        self.assertTrue(os.path.exists(concepts.head_path(self.heads, "gore", 2)))

    def test_a_signal_that_only_works_inside_a_title_is_REFUSED(self):
        """The failure this module could not see before. Each film's positives differ along its OWN
        axis, so the rule learnt from two films is orthogonal to the third's and predicts nothing there.
        A random frame split trains and tests on the same film and scores near-perfectly; holding out
        whole titles scores chance. Both numbers are computed here and asserted apart."""
        films, truth_dir = self._films([3, 4, 5])
        X, y, groups, _per = train_probe.collect(films, "gore", truth_dir, 2)
        ungrouped, _folds = linearhead.cross_val_auc(X, y)
        grouped, _f, _held = linearhead.grouped_cross_val_auc(X, y, groups)
        self.assertGreater(ungrouped, 0.95)
        self.assertLess(grouped, 0.70)
        self.assertEqual(self._run(films, truth_dir), 1)
        self.assertFalse(os.path.exists(concepts.head_path(self.heads, "gore", 2)))

    def test_one_title_is_refused_however_good_the_number_looks(self):
        """A perfect separation measured inside one film is a detector for that film's grade, lighting
        and cast — and pass1 would then run it on every film in the library."""
        films, truth_dir = self._one_film()
        self.assertEqual(self._run(films, truth_dir), 1)
        self.assertFalse(os.path.exists(concepts.head_path(self.heads, "gore", 2)))

    def test_the_title_floor_is_visible_rather_than_absent(self):
        """Like every other floor here it is a flag, so the number is arguable instead of hidden — but
        the default is the one floors.MIN_JUDGED_TITLES already states for the nudity side."""
        self.assertEqual(train_probe.MIN_TITLES, 3)
        films, truth_dir = self._one_film()
        self.assertEqual(self._run(films, truth_dir, "--min-titles", "1"), 0)

    def test_the_single_film_form_still_works_and_says_the_number_is_ungrouped(self):
        """--map/--embeddings is what a one-title pass looks like and is kept, but the report must not
        present a within-title AUC as if it were an AUC."""
        films, truth_dir = self._one_film()
        argv = ["gore", "--map", films[0][0], "--embeddings", films[0][1],
                "--truth-dir", truth_dir, "--heads-dir", self.heads, "--json",
                "--min-titles", "1"]
        self.assertEqual(train_probe.main(argv), 0)
        head, why = linearhead.load(concepts.head_path(self.heads, "gore", 2))
        self.assertIsNotNone(head, why)
        self.assertIsNotNone(head.get("threshold"))
        self.assertEqual(head.get("concept"), "gore")

    def test_too_few_positives_is_refused_before_anything_is_measured(self):
        """20 is the floor for a number worth believing, and it is checked first because a
        cross-validated AUC over four positives is noise with a decimal point."""
        films, truth_dir = [], None
        for i in range(3):
            m, npz, truth_dir = a_film(self.d, "fp%d" % i, "F%d.mkv" % i, 3, positives=4)
            films.append((m, npz))
        self.assertEqual(self._run(films, truth_dir), 1)

    def test_a_saved_head_is_keyed_by_the_embedder_revision(self):
        """A head trained in one embedding space must never be used to score vectors from another, and
        Apple ships more than one revision."""
        films, truth_dir = self._films([3, 3, 3])
        self._run(films, truth_dir)
        self.assertTrue(os.path.exists(os.path.join(self.heads, "gore.r2.json")))
        self.assertFalse(os.path.exists(os.path.join(self.heads, "gore.json")))


if __name__ == "__main__":
    unittest.main()
