"""Finding frames worth labelling. The tests here mostly guard one property: a prior may choose what
gets looked at, and must never touch what the judgement says or how the result is measured."""

import os
import shutil
import tempfile
import unittest

import mine


class RednessTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.d = tempfile.mkdtemp()
        self.paths = {}
        for name, colour in (("red", (200, 20, 20)), ("white", (250, 250, 250)),
                             ("grey", (128, 128, 128)), ("blue", (20, 20, 200)),
                             ("black", (0, 0, 0))):
            p = os.path.join(self.d, name + ".jpg")
            Image.new("RGB", (160, 90), colour).save(p, quality=95)
            self.paths[name] = p

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_white_frame_is_not_red(self):
        """Mean red channel would rank a white frame top. The score is red DOMINANCE for exactly
        that reason."""
        self.assertLess(mine.redness(self.paths["white"]), 0.05)
        self.assertGreater(mine.redness(self.paths["red"]), 0.4)

    def test_grey_blue_and_black_score_near_zero(self):
        for k in ("grey", "blue", "black"):
            self.assertLess(mine.redness(self.paths[k]), 0.05, k)

    def test_an_unreadable_frame_is_None_rather_than_zero(self):
        """Zero is a claim about the picture. A failed read is not, and ranking it as the least red
        frame would hide a broken scan."""
        self.assertIsNone(mine.redness(os.path.join(self.d, "nope.jpg")))

    def test_the_score_is_bounded(self):
        for p in self.paths.values():
            s = mine.redness(p)
            self.assertGreaterEqual(s, 0.0)
            self.assertLessEqual(s, 1.0)


class SpreadTests(unittest.TestCase):
    def test_consecutive_frames_of_one_shot_are_not_forty_judgements(self):
        """The top frames by any per-frame prior are routinely consecutive samples of one shot."""
        items = [{"frame": f, "score": 0.9 - f * 0.0001} for f in range(0, 200, 12)]
        got = mine.spread(items, "frame", 4, min_gap=48)
        frames = sorted(x["frame"] for x in got)
        self.assertTrue(all(b - a >= 48 for a, b in zip(frames, frames[1:])), frames)

    def test_it_still_prefers_the_higher_score_within_the_spread(self):
        items = [{"frame": 0, "score": 0.1}, {"frame": 1000, "score": 0.9}]
        self.assertEqual(mine.spread(items, "frame", 1, 48)[0]["frame"], 1000)

    def test_an_empty_input_is_an_empty_list(self):
        self.assertEqual(mine.spread([], "frame", 5), [])
        self.assertEqual(mine.spread(None, "frame", 5), [])

    def test_it_never_returns_more_than_the_limit(self):
        items = [{"frame": f * 100, "score": 0.5} for f in range(50)]
        self.assertEqual(len(mine.spread(items, "frame", 7, 48)), 7)


class NeighbourTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        # Two clusters plus one outlier, so "like the seeds" has an unambiguous answer.
        self.v = np.array([[1.0, 0.0, 0.0], [0.99, 0.1, 0.0], [0.98, 0.15, 0.0],
                           [0.0, 1.0, 0.0], [0.0, 0.99, 0.1],
                           [0.0, 0.0, 1.0]], dtype="float32")
        self.names = ["0.jpg", "500.jpg", "1000.jpg", "1500.jpg", "2000.jpg", "2500.jpg"]

    def test_it_returns_the_other_members_of_the_seed_cluster_first(self):
        got = mine.cosine_neighbours(self.v, self.names, [0], k=2)
        self.assertEqual([i for i, _s in got][:2], [1, 2])

    def test_a_seed_is_never_returned_as_its_own_neighbour(self):
        got = mine.cosine_neighbours(self.v, self.names, [0, 1], k=6)
        self.assertNotIn(0, [i for i, _ in got])
        self.assertNotIn(1, [i for i, _ in got])

    def test_the_mean_over_seeds_is_used_not_the_max(self):
        """Max chases one seed and returns near-duplicates of it — the same wasted-sheet failure
        `spread` prevents, one level up."""
        got = mine.cosine_neighbours(self.v, self.names, [0, 3], k=4)
        idx = [i for i, _ in got]
        self.assertIn(2, idx)
        self.assertIn(4, idx)

    def test_frames_near_a_seed_can_be_excluded_so_the_result_is_other_moments(self):
        got = mine.cosine_neighbours(self.v, self.names, [0], k=4, exclude_within=600)
        self.assertNotIn(1, [i for i, _ in got])     # frame 500 is within 600 of seed frame 0

    def test_no_seeds_yields_nothing_rather_than_everything(self):
        self.assertEqual(mine.cosine_neighbours(self.v, self.names, [], k=4), [])


class StoreTests(unittest.TestCase):
    STORE = {
        "a": {"concept": "gore", "set": "pos_x", "frame": 10, "true": True},
        "b": {"concept": "gore", "set": "pos_x", "frame": 20, "true": False},
        "c": {"concept": "gore", "set": "pos_y", "frame": 30, "true": True},
        "d": {"concept": "fighting", "set": "pos_x", "frame": 40, "true": True},
    }

    def test_rows_are_scoped_to_one_concept(self):
        self.assertEqual(len(mine.label_rows(self.STORE, "gore")), 3)
        self.assertEqual(len(mine.label_rows(self.STORE, "fighting")), 1)

    def test_coverage_counts_titles_because_a_probe_holds_whole_titles_out(self):
        """Forty judgements from one film measure that film."""
        c = mine.coverage(self.STORE, "gore")
        self.assertEqual((c["true"], c["false"], c["sets"]), (2, 1, 2))

    def test_an_unjudged_concept_reports_zero_rather_than_being_absent(self):
        self.assertEqual(mine.coverage(self.STORE, "sexual_act"),
                         {"true": 0, "false": 0, "sets": 0})


if __name__ == "__main__":
    unittest.main()
