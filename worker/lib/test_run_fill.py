"""The fill worker, with the model stood in for: what it writes, and above all where it
will not."""
import json
import os
import shutil
import tempfile
import unittest

import numpy as np

import fillcore
import run_fill

SR = 48000
NAMES = ["FL", "FR", "FC", "LFE", "BL", "BR"]


def room(n, level_db=-45.0, seed=0, chans=6):
    rng = np.random.default_rng(seed)
    return (rng.standard_normal((n, chans)) * 10 ** (level_db / 20.0)).astype("<f4")


def no_voice(x, rate, pairs):
    """A model that hears no voice anywhere: everything is background."""
    return x.copy(), np.zeros_like(x)


class Job(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pcm = os.path.join(self.tmp, "audio.gated.f32")
        self.fills = os.path.join(self.tmp, "fills.f32")

    def film(self, seconds, silent, seed=0):
        x = room(int(seconds * SR), seed=seed)
        for a, b in silent:
            x[a:b] = 0.0
        x.tofile(self.pcm)
        return x

    def spec(self, gaps, muted=()):
        return {"pcm": self.pcm, "rate": SR, "channels": NAMES, "gaps": [list(g) for g in gaps],
                "muted": [list(m) for m in muted], "model": self.tmp, "seed": 3,
                "fills": self.fills}

    def after(self):
        return np.fromfile(self.pcm, dtype="<f4").reshape(-1, len(NAMES))


class RunTests(Job):
    def test_a_gap_is_filled_and_nothing_else_in_the_file_moves(self):
        gap = (5 * SR, 6 * SR)
        before = self.film(11, [gap])
        seen = []
        got = run_fill.run(self.spec([gap]), no_voice, lambda n, t: seen.append((n, t)))
        after = self.after()
        self.assertEqual(after.shape, before.shape)
        self.assertTrue(np.array_equal(after[:gap[0]], before[:gap[0]]))
        self.assertTrue(np.array_equal(after[gap[1]:], before[gap[1]:]))
        inside = after[gap[0]:gap[1]]
        self.assertTrue(inside.any())
        level = 10 * np.log10(np.mean(inside[SR // 10:-SR // 10, 0].astype(np.float64) ** 2))
        self.assertAlmostEqual(level, -45.0 + fillcore.TRIM_DB, delta=2.5)
        self.assertEqual([(g["lo"], g["hi"], g["at"], g["filled"], g["offset"], g["why"]) for g in got],
                         [(gap[0], gap[1], [gap[0], gap[1]], True, 0, "")])
        self.assertEqual(seen[0], (0, 1))
        self.assertEqual(seen[-1], (1, 1))
        # what was kept for the gate is what was written, sample for sample
        kept = np.fromfile(self.fills, dtype="<f4").reshape(-1, len(NAMES))
        self.assertTrue(np.array_equal(kept, inside))

    def test_it_never_writes_where_the_sound_is_not_off(self):
        """A mute the decode did not make (a filter that was dropped) must stay what the
        mute gate hears as a word: the fill never covers it."""
        gap, loud = (5 * SR, 6 * SR), (8 * SR, 9 * SR)
        before = self.film(14, [gap])
        got = run_fill.run(self.spec([gap, loud]), no_voice)
        after = self.after()
        self.assertTrue(np.array_equal(after[loud[0]:loud[1]], before[loud[0]:loud[1]]))
        self.assertEqual([(g["filled"], g["at"] is None) for g in got], [(True, False), (False, True)])
        self.assertIn("not off", got[1]["why"])

    def test_the_fill_goes_where_the_silence_is_not_where_it_was_planned(self):
        real = (5 * SR + 37, 6 * SR - 203)               # switched a few ms off the plan
        before = self.film(11, [real])
        got = run_fill.run(self.spec([(5 * SR, 6 * SR)]), no_voice)
        after = self.after()
        self.assertEqual(got[0]["at"], list(real))
        self.assertTrue(np.array_equal(after[:real[0]], before[:real[0]]))
        self.assertTrue(np.array_equal(after[real[1]:], before[real[1]:]))
        self.assertTrue(after[real[0] + 2000:real[1] - 2000].any(axis=1).all())

    def test_a_mute_that_only_half_happened_is_not_filled(self):
        """The fill must never hide a fault from the mute gate: if the sound is off for only
        part of what was asked, the rest of the word is still there, and the gap is left for
        the gate to hear."""
        plan, real = (5 * SR, 7 * SR), (5 * SR, 6 * SR)
        before = self.film(12, [real])
        got = run_fill.run(self.spec([plan]), no_voice)
        self.assertEqual((got[0]["filled"], got[0]["at"]), (False, None))
        self.assertTrue(np.array_equal(self.after(), before))

    def test_the_slack_is_the_engines_number(self):
        real = (5 * SR + 1500, 6 * SR)                    # 31 ms late: past the usual 20
        self.film(11, [real])
        got = run_fill.run(self.spec([(5 * SR, 6 * SR)]), no_voice)
        self.assertFalse(got[0]["filled"])
        self.film(11, [real])
        got = run_fill.run(dict(self.spec([(5 * SR, 6 * SR)]), slack=2000), no_voice)
        self.assertTrue(got[0]["filled"])

    def test_a_muted_scene_is_never_filled_and_never_gone_by(self):
        gap, scene = (5 * SR, 6 * SR), (int(6.5 * SR), 20 * SR)
        self.film(24, [gap, scene])
        got = run_fill.run(self.spec([gap], muted=[scene]), no_voice)
        after = self.after()
        self.assertFalse(after[scene[0]:scene[1]].any())          # still silent, all of it
        self.assertTrue(got[0]["filled"])
        # the sound after the word is half a second of film, then the scene's silence: the
        # fill is as loud as the film there, not pulled down by the silence beside it
        inside = after[gap[0] + SR // 10:gap[1] - SR // 10, 2].astype(np.float64)
        self.assertAlmostEqual(10 * np.log10(np.mean(inside ** 2)), -45.0 + fillcore.TRIM_DB, delta=2.5)

    def test_two_words_close_together_keep_clear_of_each_other(self):
        a, b = (5 * SR, int(5.6 * SR)), (int(6.0 * SR), int(6.8 * SR))
        self.film(12, [a, b])
        asked = []

        def split(x, rate, pairs):
            asked.append(x.shape[1])
            return no_voice(x, rate, pairs)
        got = run_fill.run(self.spec([a, b]), split)
        self.assertEqual(len(asked), 1)                           # one window, separated once
        self.assertEqual([g["filled"] for g in got], [True, True])
        self.assertEqual(got[1]["offset"], a[1] - a[0])
        kept = np.fromfile(self.fills, dtype="<f4").reshape(-1, len(NAMES))
        self.assertEqual(len(kept), (a[1] - a[0]) + (b[1] - b[0]))

    def test_what_the_model_says_of_a_muted_span_is_thrown_away(self):
        gap = (5 * SR, 6 * SR)
        self.film(11, [gap])

        def loud_in_the_gap(x, rate, pairs):
            bg = x.copy()
            bg[:, gap[0] - 4 * SR:gap[1] - 4 * SR] = 1.0          # the window starts 4 s before
            return bg, np.zeros_like(x)
        got = run_fill.run(self.spec([gap]), loud_in_the_gap)
        inside = self.after()[gap[0] + SR // 10:gap[1] - SR // 10, 0].astype(np.float64)
        self.assertAlmostEqual(10 * np.log10(np.mean(inside ** 2)), -45.0 + fillcore.TRIM_DB, delta=2.5)
        self.assertTrue(got[0]["filled"])

    def test_a_gap_with_no_sound_to_go_by_stays_silent(self):
        gap = (1000, 3000)
        n = 4000
        np.zeros((n, 6), dtype="<f4").tofile(self.pcm)
        got = run_fill.run(self.spec([gap]), no_voice)
        self.assertEqual((got[0]["filled"], got[0]["why"]), (False, "no sound either side of it to go by"))
        self.assertFalse(self.after().any())
        self.assertEqual(os.path.getsize(self.fills), 0)

    def test_two_plans_for_one_silence_are_filled_once(self):
        gap = (5 * SR, 6 * SR)
        self.film(11, [gap])
        got = run_fill.run(self.spec([gap, (5 * SR + 100, 6 * SR - 100)]), no_voice)
        # one fill, written once, and BOTH plans say their silence holds it: a plan left
        # "not filled" would be listened to as silence and found full of its twin's fill
        self.assertEqual([(g["filled"], g["offset"], g["at"]) for g in got],
                         [(True, 0, list(gap)), (True, 0, list(gap))])
        self.assertEqual(os.path.getsize(self.fills), (gap[1] - gap[0]) * 6 * 4)

    def test_a_word_under_a_muted_scene_is_left_to_the_scenes_silence(self):
        """The scene's sound is off and stays off: a fill for a word that overlaps it would
        run on into the silence the gate listens to."""
        word, scene = (5 * SR, 6 * SR), (int(5.5 * SR), 20 * SR)
        before = self.film(24, [(word[0], scene[1])])
        got = run_fill.run(self.spec([word], muted=[scene]), no_voice)
        self.assertEqual((got[0]["filled"], got[0]["why"]), (False, "under a muted scene"))
        self.assertTrue(np.array_equal(self.after(), before))

    def test_a_file_that_is_not_whole_frames_is_refused(self):
        np.zeros(6 * 100 + 1, dtype="<f4").tofile(self.pcm)
        with self.assertRaises(ValueError):
            run_fill.run(self.spec([(10, 50)]), no_voice)


class MainTests(Job):
    def test_no_spec_and_no_model_are_said_not_raised(self):
        out = os.path.join(self.tmp, "out.json")
        self.assertEqual(run_fill.main(["--spec", os.path.join(self.tmp, "nope.json"), "--out", out]), 1)
        spec = os.path.join(self.tmp, "spec.json")
        with open(spec, "w") as f:
            json.dump(dict(self.spec([]), model=os.path.join(self.tmp, "no-model")), f)
        self.assertEqual(run_fill.main(["--spec", spec, "--out", out]), 1)
        self.assertFalse(os.path.exists(out))

    def test_where_the_model_runs(self):
        self.assertEqual(run_fill.pick_device(True, True), "cuda")
        self.assertEqual(run_fill.pick_device(False, True), "mps")
        self.assertEqual(run_fill.pick_device(False, False), "cpu")


SEPARATOR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "separator"))


def _model_here():
    try:
        return any(n.endswith(".safetensors") for n in os.listdir(SEPARATOR))
    except OSError:
        return False


@unittest.skipUnless(_model_here(), "the separation model's weights are not on this machine")
class RealModelTests(Job):
    """AS ITS OWN PROCESS, the way the engine runs it (engine/worker.build_fill_command):
    the script's own start, its own imports, its own exit code, and the model (torch) never
    in the test runner beside the other workers' native libraries, which no film has."""

    def test_the_real_model_fills_a_gap_through_the_real_entry_point(self):
        import subprocess
        import sys
        gap = (5 * SR, 6 * SR)
        before = self.film(11, [gap])
        spec = os.path.join(self.tmp, "spec.json")
        out = os.path.join(self.tmp, "out.json")
        with open(spec, "w") as f:
            json.dump(dict(self.spec([gap]), model=SEPARATOR), f)
        r = subprocess.run([sys.executable, os.path.abspath(run_fill.__file__),
                            "--spec", spec, "--out", out],
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, (r.stdout[-400:], r.stderr[-400:]))
        self.assertIn("FILLS " + out, r.stdout)
        with open(out) as f:
            doc = json.load(f)
        self.assertEqual((doc["schema"], doc["rate"], doc["channels"]), (1, SR, NAMES))
        self.assertTrue(doc["gaps"][0]["filled"])
        after = self.after()
        self.assertTrue(np.array_equal(after[:gap[0]], before[:gap[0]]))
        self.assertTrue(after[gap[0] + 2000:gap[1] - 2000].any(axis=1).all())


if __name__ == "__main__":
    unittest.main()
