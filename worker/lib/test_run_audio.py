"""The sound-event worker (run_audio.py) with the model stood in for: what it says and leaves."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

import numpy as np

import run_audio


class RunAudioTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.out = os.path.join(self.d, "events.npz")
        for name in ("make_session", "read_wav", "tag"):
            self.addCleanup(setattr, run_audio.ae, name, getattr(run_audio.ae, name))
        run_audio.ae.make_session = lambda _m: "session"
        run_audio.ae.read_wav = lambda _w: (np.zeros(16000, np.float32), 16000)

        def tag(sess, samples, window, hop, on_progress):
            on_progress(1, 2)
            on_progress(2, 2)
            return np.full((2, 527), 0.25, np.float16), 2
        run_audio.ae.tag = tag

    def run_it(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            rc = run_audio.main(["--wav", "a.wav", "--model", "m", "--out", self.out])
        return rc, said.getvalue().splitlines()

    def test_the_events_and_how_they_were_made_are_left_whole(self):
        rc, said = self.run_it()
        self.assertEqual((rc, said), (0, ["PROGRESS 1/2", "PROGRESS 2/2", "AUDIO_EVENTS " + self.out]))
        with np.load(self.out) as z:
            self.assertEqual(z["events"].shape, (2, 527))
        with open(self.out + ".json") as f:
            self.assertEqual(json.load(f)["windows"], 2)
        self.assertEqual(sorted(os.listdir(self.d)), ["events.npz", "events.npz.json"])

    def test_whatever_fails_is_said_and_leaves_nothing(self):
        for name, word in (("make_session", "session"), ("read_wav", "wav"), ("tag", "tag")):
            was = getattr(run_audio.ae, name)

            def boom(*_a, **_k):
                raise ValueError("no such thing")
            setattr(run_audio.ae, name, boom)
            rc, said = self.run_it()
            setattr(run_audio.ae, name, was)
            self.assertEqual((rc, said[-1]), (1, "ERR %s: no such thing" % word))
            self.assertEqual(os.listdir(self.d), [])


if __name__ == "__main__":
    unittest.main()
