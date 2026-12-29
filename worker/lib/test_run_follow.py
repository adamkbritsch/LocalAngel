"""The following worker: frames and readings in, a box on every frame out; and the pictures the reader is shown."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

import numpy as np
from PIL import Image

import run_follow
from test_followcore import H, N, W, Scene, pose, sloppy


class Files(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def path(self, name):
        return os.path.join(self.d, name)

    def ask(self, spec):
        """(exit code, what it printed, its answer)."""
        with open(self.path("spec.json"), "w") as f:
            json.dump(spec, f)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = run_follow.main(["--spec", self.path("spec.json"), "--out", self.path("out.json")])
        try:
            with open(self.path("out.json")) as f:
                return code, said.getvalue(), json.load(f)
        except OSError:
            return code, said.getvalue(), None


class FollowTests(Files):
    def shot(self, name, scene, n=N, looks=range(0, N, 6)):
        with open(self.path(name), "wb") as f:
            for i in range(n):
                f.write(scene.frame(i).tobytes())
        return {"id": name, "raw": self.path(name), "w": W, "h": H, "n": n,
                "looks": dict((str(i), [sloppy(scene.true(i), i)]) for i in looks)}

    def test_every_frame_of_a_shot_has_its_box(self):
        s = Scene(lambda n: pose(3.0 * n - 70, 1.2 * n - 30))
        code, said, got = self.ask({"pieces": [self.shot("one", s)]})
        self.assertEqual(code, 0)
        self.assertIn("FOLLOWED %s" % self.path("out.json"), said)
        self.assertIn("PROGRESS 1/1", said)
        one = got["results"][0]
        self.assertEqual((one["id"], one["why"], len(one["boxes"]), len(one["sure"])), ("one", "", N, N))
        for i in range(N):
            x0, y0, x1, y1 = s.true(i)
            self.assertTrue([b for b in one["boxes"][i] if b[0] <= x0 and b[1] <= y0 and b[2] >= x1 and b[3] >= y1], i)

    def test_a_shot_whose_frames_are_not_all_there_is_not_followed(self):
        """A decode that stopped short: the numbers of its frames cannot be trusted either."""
        s = Scene(lambda n: pose())
        piece = dict(self.shot("short", s, n=20, looks=(0, 6)), n=N)
        code, _said, got = self.ask({"pieces": [piece]})
        self.assertEqual(code, 0)
        self.assertEqual(got["results"][0]["boxes"], [])
        self.assertIn("20 of 49", got["results"][0]["why"])

    def test_one_shot_that_breaks_costs_only_itself(self):
        s = Scene(lambda n: pose())
        bad = {"id": "gone", "raw": self.path("nowhere"), "w": W, "h": H, "n": N, "looks": {"0": [[1, 1, 50, 50]]}}
        code, _said, got = self.ask({"pieces": [bad, self.shot("good", s)]})
        self.assertEqual(code, 0)
        self.assertEqual([(r["id"], bool(r["why"])) for r in got["results"]], [("gone", True), ("good", False)])


class PictureTests(Files):
    def setUp(self):
        super(PictureTests, self).setUp()
        Image.fromarray(np.full((400, 800, 3), 200, np.uint8)).save(self.path("still.png"))

    def made(self, **item):
        _code, _said, got = self.ask({"pictures": [dict({"id": "p", "image": self.path("still.png"),
                                                         "out": self.path("p.jpg")}, **item)]})
        self.assertEqual(got["pictures"], ["p"])
        return np.asarray(Image.open(self.path("p.jpg")).convert("L")).astype(int)

    def test_a_box_is_painted_black_and_nothing_else(self):
        px = self.made(boxes=[[0.25, 0.25, 0.5, 0.5]])
        self.assertEqual(px.shape, (400, 800))
        self.assertLess(px[104:196, 204:396].max(), 12)
        self.assertGreater(min(px[:92].min(), px[208:].min(), px[:, :192].min(), px[:, 408:].min()), 188)

    def test_a_part_of_it_is_shown_larger(self):
        px = self.made(boxes=[[0.25, 0.25, 0.5, 0.5]], crop=[0.25, 0.25, 0.5, 0.75], wide=600)
        self.assertEqual(px.shape, (600, 600))
        self.assertLess(px[:290].max(), 12)
        self.assertGreater(px[310:].min(), 188)

    def test_but_never_more_than_four_times(self):
        self.assertEqual(self.made(crop=[0.0, 0.0, 0.1, 0.1], wide=960).shape, (160, 320))

    def test_a_picture_that_cannot_be_opened_is_left_out(self):
        code, _said, got = self.ask({"pictures": [{"id": "x", "image": self.path("none.png"), "out": self.path("x.jpg")}]})
        self.assertEqual((code, got["pictures"]), (0, []))


class SpecTests(Files):
    def test_a_question_that_cannot_be_read_is_an_error(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = run_follow.main(["--spec", self.path("nothing.json"), "--out", self.path("out.json")])
        self.assertEqual(code, 1)
        self.assertIn("ERR", said.getvalue())


if __name__ == "__main__":
    unittest.main()
