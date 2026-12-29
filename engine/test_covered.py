"""Every mute has some sound in it (decided 2026-12-28): the ways a fill can fail, through the real commands, the real worker and the gate."""
import os
import shutil
import subprocess
import unittest

import deps  # noqa: F401
import numpy as np

import muteqc
import soundfill
import test_soundfill
import worker

SR = 48000


@unittest.skipUnless(os.path.exists(worker.WORKER_PY), "the worker is not on this machine")
class CoveredTests(test_soundfill.RealFfmpeg):
    """20 s of 7.1: a word at 2 s, one whose slot runs into a scene at 14.8, a sex scene from 8 to
    11, and a scene from 15 to 17 s nobody makes a sound for. No model anywhere."""

    WORDS = [(2.0, 3.0), (14.8, 15.3)]
    FULL = [(8.0, 11.0), (15.0, 17.0)]
    SCENES = [(8.0, 11.0, "sex")]
    ALL = {"voice": 0, "background": 3, "silent": 0, "why": {}}

    def setUp(self):
        super(CoveredTests, self).setUp()
        worker.run_fill = self._run_fill                                   # the real one
        soundfill.model_ready = lambda model_dir=None: (False, "no separation model")

    def track(self, *a, **kw):
        kw.setdefault("scenes", self.SCENES)
        return super(CoveredTests, self).track(*a, **kw)

    def sound(self):
        r = subprocess.run([self.ff, "-v", "error", "-i", self.out, "-f", "f32le", "-"], capture_output=True)
        return np.frombuffer(r.stdout, "<f4").reshape(-1, 6)

    def check(self, rec):
        return muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec)

    def quietest(self, a, b):
        """The quietest tenth of a second in [a, b): dead silence is -inf."""
        x = self.sound()[int(a * SR) + 256:int(b * SR) + 256, :3]
        n = len(x) // 4800
        p = (x[:n * 4800] ** 2).reshape(n, -1).mean(axis=1)
        return 10 * np.log10(p.min() + 1e-20)

    def covered(self, rec):
        self.assertEqual(soundfill.mute_summary(rec), self.ALL)
        for a, b in self.WORDS[:1] + self.FULL:
            self.assertGreater(self.quietest(a + 0.05, b - 0.05), -75.0, (a, b))
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_with_no_model_every_mute_is_covered(self):
        rec, why = self.track()
        self.assertEqual(why, "")
        self.covered(rec)
        self.assertEqual(soundfill.scene_summary(rec)["left"], {"no separation model": 1})
        self.assertEqual(soundfill.scene_summary(rec)["kept"], 0)     # room tone is not its own sound

    def test_a_worker_that_fails_is_asked_for_the_room_alone(self):
        soundfill.model_ready, asked = lambda model_dir=None: (True, ""), []

        def once(spec, out, **kw):
            asked.append(spec)
            return (False, "it broke") if len(asked) == 1 else self._run_fill(spec, out, **kw)
        worker.run_fill = once
        rec, why = self.track()
        self.assertEqual((why, len(asked)), ("", 2))
        self.covered(rec)
        self.assertIn("it broke", str(soundfill.scene_summary(rec)["left"]))

    def test_a_scene_that_could_not_be_made_with_words_in_it_and_over_its_edge(self):
        """The models are here and the scene fails: its silence, the word in it and the word that
        runs out of it are covered in one go, and each part is held to what the film had there."""
        soundfill.model_ready, asked = lambda model_dir=None: (True, ""), []

        def broken(spec_json, out_json, **kw):
            import json
            asked.append(spec_json)
            with open(spec_json) as f:
                spec = json.load(f)
            self.assertIn("scenes", spec)
            with open(spec_json, "w") as f:
                json.dump(dict(spec, model=None), f)
            return self._run_fill(spec_json, out_json, **kw)
        worker.run_fill = broken
        self.WORDS = [(2.0, 3.0), (9.0, 9.5), (10.7, 11.5)]
        rec, why = self.track(words=self.WORDS)
        self.assertEqual((why, len(asked)), ("", 1))
        self.assertEqual(soundfill.mute_summary(rec)["silent"], 0)
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_a_worker_that_is_not_there_is_the_plain_mutes(self):
        worker.run_fill = lambda *a, **k: (False, "could not start the fill worker")
        rec, why = self.track()
        self.assertIsNone(rec)
        self.assertIn("could not start", why)

    def test_switched_off_nothing_is_asked(self):
        worker.run_fill = lambda *a, **k: self.fail("asked")
        rec, why = self.track(ask=False)
        self.assertEqual((rec, why), (None, soundfill.SWITCHED_OFF))

    def test_a_cancel_is_a_cancel(self):
        asked = []
        worker.run_fill = lambda *a, **k: (asked.append(a), (False, soundfill.cancel.REASON))[1]
        self.assertEqual((self.track(), len(asked)), ((None, soundfill.cancel.REASON), 1))

    def test_a_track_at_another_rate_is_covered_too(self):
        src = os.path.join(self.d, "cd.wav")
        r = subprocess.run([self.ff, "-v", "error", "-y", "-i", self.src, "-ar", "44100", "-c:a", "pcm_s24le", src],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        rec, why = self.track(src=src, stream=dict(self.stream, sample_rate="44100"))
        self.assertEqual(why, "")
        self.assertAlmostEqual(len(self.sound()) / float(SR), 20.0, delta=0.05)
        self.covered(rec)

    def test_a_cover_the_gate_refuses_is_made_again_softer(self):
        """Loud white noise is more than the codec can hold: the mute gets the same sound made
        easier for it, not silence."""
        def loud(spec_json, out_json, **kw):
            import json
            got = self._run_fill(spec_json, out_json, **kw)
            with open(out_json) as f:
                g = json.load(f)["gaps"][0]
            with open(spec_json) as f:
                spec = json.load(f)
            (a, b), at = g["at"], g["offset"]
            block = test_soundfill._noise(b - a, 6, -25.0, 5).astype("<f4")
            for path, p in ((spec["pcm"], a), (spec["fills"], at)):
                m = np.memmap(path, dtype="<f4", mode="r+").reshape(-1, 6)
                m[p:p + b - a] = block
                m.flush()
            return got
        worker.run_fill = loud
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertTrue(rec["gaps"][0]["softer"])
        self.covered(rec)

    def test_a_long_mute_with_a_line_in_it_is_not_silent_round_the_line(self):
        """FOUND in Pulp Fiction at G, 2:10:11: 7.5 s muted, a line of 2.4 s in it, and nothing else:
        what the gate refused was not made softer, because somebody speaks over it."""
        voice = os.path.join(self.d, "v.f32")
        (0.1 * np.sin(2 * np.pi * 440.0 * np.arange(SR) / SR)).astype("<f4").tofile(voice)

        def loud(spec_json, out_json, **kw):
            import json
            got = self._run_fill(spec_json, out_json, **kw)
            with open(out_json) as f:
                g = json.load(f)["gaps"][0]
            with open(spec_json) as f:
                spec = json.load(f)
            (a, b), at = g["at"], g["offset"]
            block = test_soundfill._noise(b - a, 6, -25.0, 5).astype("<f4")
            for path, p in ((spec["pcm"], a), (spec["fills"], at)):
                m = np.memmap(path, dtype="<f4", mode="r+").reshape(-1, 6)
                m[p:p + b - a] = block
                m.flush()
            return got
        worker.run_fill, self.WORDS = loud, [(2.0, 7.0), (14.8, 15.3)]
        rec, why = self.track(voices={"sound": voice, "lines": [
            {"id": "a", "lo": 3 * SR, "hi": 4 * SR, "offset": 0, "ok": True}]})
        self.assertEqual(why, "")
        self.assertEqual(soundfill.voice_summary(rec)["spoken"], 1)
        self.assertEqual(soundfill.mute_summary(rec), {"voice": 1, "background": 2, "silent": 0, "why": {}})
        self.assertGreater(self.quietest(2.05, 6.95), -75.0)
        x = self.sound()[256:, 2]
        tone = lambda a, b: 2.0 / (b - a) * abs((x[a:b] * np.exp(-2j * np.pi * 440.0 * np.arange(b - a) / SR)).sum())
        self.assertAlmostEqual(tone(int(3.1 * SR), int(3.9 * SR)), 0.1, delta=0.01)
        self.assertLess(tone(int(5.1 * SR), int(5.9 * SR)), 0.005, "nothing of the line in the sound round it")
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_what_is_never_made_softer(self):
        """A line somebody says, the sound under one from end to end, what was made softer once, and what is
        too short to be steady: those go back to silence instead (the caller's work), untouched here."""
        pcm, fills = os.path.join(self.d, "s.f32"), os.path.join(self.d, "f.f32")
        x = test_soundfill._noise(12 * SR, 1, -30.0, 7).astype("<f4")
        for path in (pcm, fills):
            x.tofile(path)
        row = lambda a, b, **k: dict({"at": [int(a * SR), int(b * SR)], "offset": int(a * SR), "filled": True}, **k)
        rows = [row(0, 1), row(2, 3, voice=True), row(4, 5), row(6, 7, softer=True), row(8, 8.05), row(10, 11, filled=False)]
        rec = {"channels": ["FC"], "gaps": rows, "beds": [], "fills": fills,
               "lines": [{"lo": 4 * SR, "hi": int(4.95 * SR), "why": ""}, {"lo": 0, "hi": SR, "why": "refused"}]}
        self.assertEqual(soundfill.soften(pcm, rec, range(6)), [1, 2, 3, 4, 5])
        after = np.fromfile(pcm, "<f4").reshape(x.shape)
        self.assertFalse(np.array_equal(after[:SR], x[:SR]))
        self.assertTrue(np.array_equal(after[SR:], x[SR:]))

    def test_the_softer_sound_is_as_loud_as_what_it_replaces_and_a_little_under(self):
        rng = np.random.default_rng(3)
        x = (rng.standard_normal((SR, 2)) * [0.01, 0.001]).astype("<f4")
        x[:, 0] = np.convolve(x[:, 0], np.ones(16) / 16.0, "same")             # nothing much over 3 kHz
        y = soundfill.steady(x, 5)
        db = lambda v: 10 * np.log10(np.mean(v[4000:-4000].astype(float) ** 2))
        self.assertAlmostEqual(db(y[:, 0]), db(x[:, 0]) + soundfill.SOFTER_DB, delta=1.0)
        halves = [db(np.concatenate([np.zeros(4000), p, np.zeros(4000)])) for p in np.split(y[4000:44000, 0], 10)]
        self.assertLess(max(halves) - min(halves), 3.0)
        self.assertEqual(y.dtype, np.dtype("<f4"))

    def test_a_cover_with_the_word_in_it_is_refused(self):
        """The gate is no easier on room tone than on a fill."""
        rec, _why = self.track()
        pcm = os.path.join(self.d, "again.f32")
        x = self.sound()[256:].copy()
        x.astype("<f4").tofile(pcm)
        for span in (self.WORDS[0], self.FULL[1]):
            a, b = int(span[0] * SR) + 4000, int(span[1] * SR) - 4000
            taken = np.fromfile(rec["taken"], "<f4").reshape(-1, 6)
            at = soundfill.kept_run([tuple(r) for r in rec["taken_ranges"]], a, b)[0]
            y = x.copy()
            y[a:b] += taken[at:at + b - a] * 10 ** (-10 / 20.0)
            y.astype("<f4").tofile(pcm)
            r = subprocess.run(soundfill.build_encode_command(self.ff, pcm, rec["layout"], self.out), capture_output=True)
            self.assertEqual(r.returncode, 0)
            self.assertFalse(self.check(rec)[0], span)


for _name in [n for n in dir(CoveredTests) if n.startswith("test_") and n not in CoveredTests.__dict__]:
    setattr(CoveredTests, _name, None)

if __name__ == "__main__":
    unittest.main()
