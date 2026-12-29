# PARTS 3
"""A muted scene's own background, engine side (the people go, the rest stays).
What the worker is given and never given, what is kept of its answer, and the mute gate's
question of a scene that is no longer silent. The worker's own tests are test_scenebed and
test_run_fill."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it
import numpy as np

import channels
import muteqc
import shotsound
import soundfill
import test_soundfill
import worker
from test_soundfill import _room

SR = soundfill.RATE
NAMES = ["FL", "FR", "FC", "LFE", "SL", "SR"]


class SpanTests(unittest.TestCase):
    def test_what_stays_silent_is_what_is_not_made_again(self):
        self.assertEqual(soundfill.silent_spans([(8.0, 13.0), (15.0, 17.0)], [(8.0, 13.0, "sex")]),
                         [(15.0, 17.0)])
        self.assertEqual(soundfill.silent_spans([(8.0, 13.0)], [(9.0, 11.0, "sex")]),
                         [(8.0, 9.0), (11.0, 13.0)])
        self.assertEqual(soundfill.silent_spans([(8.0, 13.0)], None), [(8.0, 13.0)])
        self.assertEqual(soundfill.silent_spans(None, [(1.0, 2.0, "sex")]), [])


class CommandTests(unittest.TestCase):
    def command(self, **kw):
        kw = dict(dict(word_spans=[(10.0, 10.4)], full_spans=[(8.0, 13.0), (15.0, 17.0)],
                       ranges=[(1996, 2084)], silent=[(15.0, 17.0)], film_path="/w/s.f32",
                       film_ranges=[(1000, 3200)]), **kw)
        return soundfill.build_decode_command("ffmpeg", "/film.mkv", 0, kw["word_spans"], kw["full_spans"],
                                              "5.1(side)", "/w/a.f32", "/w/t.f32", kw["ranges"],
                                              silent=kw["silent"], film_path=kw["film_path"],
                                              film_ranges=kw["film_ranges"])

    def test_a_scene_reaches_the_worker_through_the_word_mutes(self):
        """THE RULE, structurally: "don't use any audio that happens at the same time as the
        swear word" holds inside a scene too, because the film's own sound of a scene is
        decoded through the same gate that silences the word."""
        cmd = self.command()
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("asplit=3[g][t][s]", graph)
        scenes = [p for p in graph.split(";") if p.startswith("[s]")][0]
        self.assertEqual(scenes, "[s]%s,%s,aselect='between(n,1000,3199)'[scenes]"
                         % (channels.gate([(10.0, 10.4)]), channels.gate([(15.0, 17.0)])))
        self.assertEqual(cmd[-7:], ["-map", "[scenes]", "-c:a", "pcm_f32le", "-f", "f32le", "/w/s.f32"])
        # the track itself is still silent for the whole of every scene
        gated = [p for p in graph.split(";") if p.startswith("[g]")][0]
        self.assertIn(channels.gate([(8.0, 13.0), (15.0, 17.0)]), gated)

    def test_a_film_with_no_scene_to_make_is_asked_what_it_always_was(self):
        cmd = self.command(film_path=None, film_ranges=None, silent=None)
        self.assertEqual(cmd, soundfill.build_decode_command(
            "ffmpeg", "/film.mkv", 0, [(10.0, 10.4)], [(8.0, 13.0), (15.0, 17.0)], "5.1(side)",
            "/w/a.f32", "/w/t.f32", [(1996, 2084)]))
        self.assertNotIn("[s]", cmd[cmd.index("-filter_complex") + 1])

    def test_a_film_with_scenes_and_no_muted_word(self):
        cmd = self.command(word_spans=[], ranges=[])
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("asplit=2[g][s]", graph)
        self.assertNotIn("[taken]", " ".join(cmd))
        self.assertNotIn("/w/t.f32", cmd)

    def test_what_the_worker_is_told_of_a_scene(self):
        self.addCleanup(setattr, soundfill, "SOUNDS_DIR", soundfill.SOUNDS_DIR)
        soundfill.SOUNDS_DIR = "/nowhere"
        spec = soundfill.worker_spec(
            "/w/a.f32", NAMES, [(480000, 499200), (724800, 734400)], [(720000, 816000)],
            "/w/fills.f32", "/m", scenes=[(384000, 624000, "sex")], film="/w/scenes.f32",
            film_ranges=[(1000, 3200)], listener="/ced.onnx")
        self.assertEqual(spec["scenes"], {"pcm": "/w/scenes.f32", "ranges": [[240000, 768000]],
                                          "spans": [{"lo": 384000, "hi": 624000, "kind": "sex"}],
                                          "listener": "/ced.onnx"})
        # a word inside a scene that is made again is asked for; one in a silent scene is not
        self.assertEqual(spec["gaps"], [[480000, 499200]])
        self.assertNotIn("/film.mkv", json.dumps(spec))

    def test_the_worker_is_handed_as_much_film_round_a_scene_as_it_looks_at(self):
        path = os.path.join(os.path.dirname(os.path.abspath(worker.RUN_FILL)), "scenebed.py")
        with open(path) as f:
            line = [ln for ln in f if ln.startswith("CONTEXT_S =")][0]
        self.assertEqual(float(line.split("=")[1].split("#")[0]), soundfill.SCENE_CONTEXT_S)


class RecordTests(unittest.TestCase):
    """A scene from 8 to 13 s with a word at 10.0 to 10.4: two pieces of new sound, and the
    word filled between them."""
    WORDS, FULL = [(10.0, 10.4)], [(8.0, 13.0), (15.0, 17.0)]
    SCENES = [(8.0, 13.0, "sex")]

    def rec(self, beds=None, word=True):
        gaps = soundfill.sample_spans(self.WORDS)
        lo, hi = gaps[0]
        beds = [(384000, lo), (hi, 624000)] if beds is None else beds
        result = {"device": "cpu",
                  "gaps": [{"lo": lo, "hi": hi, "at": [lo, hi], "offset": 0, "filled": word, "why": ""}],
                  "scenes": [{"lo": 384000, "hi": 624000, "kind": "sex", "why": "", "info": []}],
                  "beds": [{"scene": 0, "lo": a, "hi": b, "at": [a, b], "offset": 0, "filled": True,
                            "why": ""} for a, b in beds]}
        return soundfill.record(self.WORDS, gaps, result, "5.1(side)", NAMES, "/f", "/t",
                                [(1996, 2084)], "M/r2", muted=soundfill.sample_spans([(15.0, 17.0)]),
                                film="/s", film_ranges=[(1000, 3200)])

    def test_the_scenes_and_their_new_sound_are_kept_beside_the_words(self):
        rec = self.rec()
        self.assertEqual((len(rec["gaps"]), len(rec["scenes"]), len(rec["beds"])), (1, 1, 2))
        self.assertEqual((rec["film"], rec["film_ranges"]), ("/s", [[1000, 3200]]))
        self.assertEqual(soundfill.scene_summary(rec), {"kept": 1, "of": 1, "silent_s": 0.0, "left": {}})
        self.assertTrue(soundfill.anything(rec))
        self.assertTrue(soundfill.anything(self.rec(word=False)))
        self.assertFalse(soundfill.anything(self.rec(beds=[], word=False)))

    def test_a_film_whose_words_alone_are_filled_has_none(self):
        rec = soundfill.record([(1.0, 2.0)], [(48000, 96000)], {"gaps": []}, "5.1", NAMES, "/f", "/t",
                               [], "M")
        self.assertEqual((rec["scenes"], rec["beds"]), ([], []))
        self.assertEqual(soundfill.scene_summary(rec), {"kept": 0, "of": 0, "silent_s": 0.0, "left": {}})

    def test_new_sound_is_listened_to_a_second_at_a_time_and_whole(self):
        """Pooled over eight seconds a moment of the film's sound put back would read a tenth
        of itself. Where one piece runs into the next there is no edge, so nothing is skipped."""
        rec = self.rec(beds=[(384000, 432000), (432000, 480000), (499200, 624000)], word=False)
        wins, short, uncovered = soundfill.windows(rec, 0.05, 0.03, 0.04)
        self.assertEqual((short, uncovered), (0, []))
        self.assertEqual(sorted(set(w["index"] for w in wins)), [1, 2, 3])        # after the one word
        self.assertTrue(all(w["hi"] - w["lo"] <= SR for w in wins))
        at = [(w["lo"], w["hi"]) for w in wins]
        self.assertEqual(at[0][0], 384000 + 2400)                                 # inside its edge
        self.assertEqual([a for a in at if a[1] == 432000][0][1], [a for a in at if a[0] == 432000][0][0])
        self.assertEqual(at[-1][1], 624000 - 1440)
        self.assertEqual(sum(b - a for a, b in at), 240000 - 19200 - 2 * (2400 + 1440))

    def test_what_is_left_of_a_scene_is_still_silence(self):
        self.assertEqual(soundfill.left_silent(self.rec(), self.FULL), [(15.0, 17.0)])
        self.assertEqual(soundfill.left_silent(self.rec(word=False), self.FULL), [(10.0, 10.4), (15.0, 17.0)])
        got = soundfill.left_silent(self.rec(beds=[(384000, 480000)]), self.FULL)
        self.assertEqual(got, [(10.4, 13.0), (15.0, 17.0)])
        self.assertEqual(soundfill.left_silent(None, self.FULL), self.FULL)
        # the few milliseconds a mute may land late by are no silence to listen for
        self.assertEqual(soundfill.left_silent(self.rec(beds=[(384240, 480000), (499200, 624000 - 240)]),
                                               self.FULL), [(15.0, 17.0)])

    def test_a_piece_that_goes_takes_the_word_beside_it(self):
        """A filled word with silence round it is a lone breath of room in a silent scene."""
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        pcm = os.path.join(d, "a.f32")
        np.ones((700000, 6), dtype="<f4").tofile(pcm)
        rec = self.rec()
        soundfill.unfill(pcm, rec, [2])
        got = np.fromfile(pcm, "<f4").reshape(-1, 6)
        self.assertEqual([b["filled"] for b in rec["beds"]], [True, False])
        self.assertEqual(rec["beds"][1]["why"], soundfill.UNPROVEN)
        self.assertEqual((rec["gaps"][0]["filled"], rec["gaps"][0]["why"]), (False, soundfill.UNPROVEN))
        self.assertFalse(got[480000:624000].any())
        self.assertTrue(got[:480000].all() and got[624000:].all())
        self.assertEqual(soundfill.scene_summary(rec)["silent_s"], 3.0)


class RemovedTests(unittest.TestCase):
    def test_what_must_not_be_heard_is_what_the_new_sound_does_not_have(self):
        """The bass speaker comes back low-passed, so what is not the new sound there IS the
        new sound, upside down. Held against "the film less the new sound", which has the new
        sound in it too, that read as the film at -35 dB (2026-12-28, this file's first run)."""
        room, voice = _room(SR, 2, -30.0, 1), _room(SR, 2, -20.0, 2)
        gone = soundfill.removed(room + voice, room)
        self.assertGreater(np.corrcoef(gone[:, 0], voice[:, 0])[0, 1], 0.99)
        for c in range(2):
            self.assertAlmostEqual(float((gone[:, c] * room[:, c]).sum() / (room[:, c] ** 2).sum()), 0.0, 6)
        # nothing taken out, nothing to look for; and no new sound is the film whole
        self.assertLess(np.abs(soundfill.removed(room, room)).max(), 1e-9)
        self.assertTrue(np.array_equal(soundfill.removed(voice, np.zeros_like(voice)), voice))


def fake_scene_worker(level_db=-30.0, hole=None, fail=None, scene_why=None, piece_s=2.0):
    """The worker's file protocol for scenes: a room's noise in place of each scene's own
    sound, in pieces, clear of the muted words, which are then filled (test_soundfill's fake).
    `hole`: seconds of the scene left silent. `scene_why`: no scene can be made."""
    words = test_soundfill.fake_fill_worker(level_db=level_db)

    def run(spec_json, out_json, **kw):
        if fail:
            return False, fail
        with open(spec_json) as f:
            spec = json.load(f)
        c, job = len(spec["channels"]), spec.get("scenes")
        ok, path = words(spec_json, out_json, **kw)
        with open(path) as f:
            doc = json.load(f)
        frames = np.memmap(spec["pcm"], dtype="<f4", mode="r+").reshape(-1, c)
        written = os.path.getsize(spec["fills"]) // (4 * c)
        scenes, beds = [], []
        with open(spec["fills"], "ab") as keep:
            for i, s in enumerate((job or {}).get("spans") or []):
                scenes.append(dict(s, why=scene_why or "", info=[]))
                if scene_why:
                    continue
                quiet = np.flatnonzero(~frames[s["lo"]:s["hi"]].any(axis=1)) + s["lo"]
                runs = np.split(quiet, np.flatnonzero(np.diff(quiet) > 1) + 1)
                if hole:
                    runs = [r[(r < hole[0] * SR) | (r >= hole[1] * SR)] for r in runs]
                    runs = [q for r in runs if len(r) for q in np.split(r, np.flatnonzero(np.diff(r) > 1) + 1)]
                for r in runs:
                    for a in range(int(r[0]), int(r[-1]) + 1, int(piece_s * SR)):
                        b = min(int(r[-1]) + 1, a + int(piece_s * SR))
                        block = _room(b - a, c, level_db, a).astype("<f4")
                        frames[a:b] = block
                        keep.write(block.tobytes())
                        beds.append({"scene": i, "lo": a, "hi": b, "at": [a, b], "offset": written,
                                     "filled": True, "why": ""})
                        written += b - a
        frames.flush()
        del frames
        with open(out_json, "w") as f:
            json.dump(dict(doc, schema=2, scenes=scenes, beds=beds), f)
        return True, out_json
    return run


class RealFfmpeg(test_soundfill.RealFfmpeg):
    """The same 20 s 7.1 track, with a scene that is made again (8 to 13 s, a word muted in it
    at 10) and one that stays silent (15 to 17 s), through the real commands and the gate."""

    WORDS = [(2.0, 3.0), (10.0, 10.4)]
    FULL = [(8.0, 13.0), (15.0, 17.0)]
    SCENES = [(8.0, 13.0, "sex")]

    def setUp(self):
        super(RealFfmpeg, self).setUp()
        worker.run_fill = fake_scene_worker()
        ready = soundfill.listener_ready
        self.addCleanup(setattr, soundfill, "listener_ready", ready)
        soundfill.listener_ready = lambda: ("/ced.onnx", "")

    def track(self, scenes=None, **kw):
        return super(RealFfmpeg, self).track(scenes=self.SCENES if scenes is None else scenes, **kw)

    def check(self, path, rec, words=None, full=None):
        stages = []
        ok, rep = muteqc.check(path, self.WORDS if words is None else words,
                               self.FULL if full is None else full, [], ffmpeg=self.ff, fills=rec,
                               on_stage=lambda what, n: stages.append((what, n)))
        return ok, rep, stages

    def test_the_scene_comes_back_as_its_new_sound_and_the_gate_passes_it(self):
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual(soundfill.scene_summary(rec)["kept"], 1)
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            spec = json.load(f)
        self.assertEqual(spec["muted"], [[720000, 816000]])            # the scene that stays silent
        self.assertEqual(spec["scenes"]["spans"], [{"lo": 384000, "hi": 624000, "kind": "sex"}])
        # what it was given of the film: the scene and three seconds either side, the word silent
        film = np.fromfile(spec["scenes"]["pcm"], "<f4").reshape(-1, 6)
        lo, hi = spec["scenes"]["ranges"][0]
        self.assertEqual((lo, hi, len(film)), (240000, 768000, 528000))
        self.assertFalse(film[480240 - lo:499200 - lo].any())
        self.assertFalse(film[720240 - lo:].any())                     # and so is the silent scene
        self.assertTrue(film[500000 - lo:600000 - lo].any(axis=1).all())
        ok, rep, stages = self.check(self.out, rec)
        self.assertTrue(ok, rep)
        self.assertEqual(stages[0], ("full", 1))
        self.assertEqual(rep["full"]["windows"], 1)                     # 15 to 17 s alone
        self.assertLess(rep["fills"]["worst_residual_db"], soundfill.RESIDUAL_DB)
        self.assertLess(rep["fills"]["worst_leak_db"], muteqc.SILENT_DB)

    def test_without_the_record_a_scene_with_sound_is_refused(self):
        self.track()
        ok, rep, _stages = self.check(self.out, None)
        self.assertFalse(ok)
        # and with a record that has no scene in it
        rec, _why = self.track(scenes=[])
        rec2, _why = self.track()
        ok, rep, _stages = self.check(self.out, dict(rec2, beds=[], scenes=[]))
        self.assertFalse(ok)
        self.assertIn("full mute", rep["error"])

    def test_a_scene_with_no_muted_word_in_the_film(self):
        rec, why = self.track(words=[])
        self.assertEqual(why, "")
        ok, rep, _stages = self.check(self.out, rec, words=[])
        self.assertTrue(ok, rep)

    def test_what_the_worker_left_silent_is_listened_to_as_silence(self):
        worker.run_fill = fake_scene_worker(hole=(11.0, 12.0))
        rec, why = self.track()
        self.assertEqual(why, "")
        ok, rep, stages = self.check(self.out, rec)
        self.assertTrue(ok, rep)
        self.assertEqual(stages[0], ("full", 2))
        self.assertAlmostEqual(soundfill.scene_summary(rec)["silent_s"], 1.0, 2)

    def test_a_scene_that_cannot_be_made_is_silent_as_it_always_was(self):
        worker.run_fill = fake_scene_worker(scene_why="no memory")
        rec, why = self.track(words=[(2.0, 3.0)])
        self.assertEqual(why, "")
        self.assertEqual(soundfill.scene_summary(rec), {"kept": 0, "of": 1, "silent_s": 5.0,
                                                        "left": {"no memory": 1}})
        ok, rep, stages = self.check(self.out, rec, words=[(2.0, 3.0)])
        self.assertTrue(ok, rep)
        self.assertEqual(stages[0], ("full", 2))

    def test_the_scenes_own_sound_put_back_is_refused(self):
        """A moan 30 dB under the new room, for a third of a second."""
        rec, _why = self.track()
        pcm = os.path.join(self.d, "again.f32")
        taken = os.path.join(self.d, "again-t.f32")
        r = subprocess.run(soundfill.build_decode_command(
            self.ff, self.src, 0, self.WORDS, self.FULL, rec["layout"], pcm, taken,
            [tuple(x) for x in rec["taken_ranges"]]), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        frames = np.fromfile(pcm, "<f4").reshape(-1, 6).copy()
        fills = np.fromfile(rec["fills"], "<f4").reshape(-1, 6)
        film = np.fromfile(rec["film"], "<f4").reshape(-1, 6)
        for g in rec["gaps"] + rec["beds"]:
            a, b = g["at"]
            frames[a:b] = fills[g["offset"]:g["offset"] + b - a]

        def encoded(name):
            out = os.path.join(self.d, name)
            frames.astype("<f4").tofile(pcm)
            r = subprocess.run(soundfill.build_encode_command(self.ff, pcm, rec["layout"], out),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return out
        ok, rep, _s = self.check(encoded("same.eac3"), rec)
        self.assertTrue(ok, rep)
        a, b = int(11.5 * SR), int(11.8 * SR)
        at = soundfill.offset_in([tuple(x) for x in rec["film_ranges"]], a)
        frames[a:b] += film[at:at + b - a] * 10 ** (-20 / 20.0)
        ok, rep, _s = self.check(encoded("moan.eac3"), rec)
        self.assertFalse(ok)
        self.assertIn("0:00:11", rep["error"])
        self.assertIn("the film's own sound", rep["error"])
        self.assertIn("scene", rep["error"])

    def test_a_piece_the_codec_cannot_hold_goes_back_to_silence_alone(self):
        self.refused_twice()
        whole = fake_scene_worker()

        def run(spec_json, out_json, **kw):
            got = whole(spec_json, out_json, **kw)
            with open(out_json) as f:
                doc = json.load(f)
            with open(spec_json) as f:
                spec = json.load(f)
            row = doc["beds"][-1]
            a, b = row["at"]
            loud = test_soundfill._noise(b - a, 6, -25.0, 5).astype("<f4")
            for path, at in ((spec["pcm"], a), (spec["fills"], row["offset"])):
                m = np.memmap(path, dtype="<f4", mode="r+").reshape(-1, 6)
                m[at:at + b - a] = loud
                m.flush()
            return got
        worker.run_fill = run
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual([b["filled"] for b in rec["beds"]], [True] * (len(rec["beds"]) - 1) + [False])
        ok, rep, _stages = self.check(self.out, rec)
        self.assertTrue(ok, rep)

    def test_with_nobody_to_listen_the_scenes_stay_silent_and_the_words_are_filled(self):
        soundfill.listener_ready = lambda: (None, "the sound listener is not downloaded")
        rec, why = self.track(words=[(2.0, 3.0)])
        self.assertEqual(why, "")
        self.assertEqual(soundfill.scene_summary(rec), {
            "kept": 0, "of": 1, "silent_s": 5.0, "left": {"the sound listener is not downloaded": 1}})
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            spec = json.load(f)
        self.assertNotIn("scenes", spec)
        self.assertEqual(spec["muted"], [[384000, 624000], [720000, 816000]])
        ok, rep, _stages = self.check(self.out, rec, words=[(2.0, 3.0)])
        self.assertTrue(ok, rep)

    def test_the_real_worker_and_models_make_a_scene_the_gate_passes(self):
        if not (os.path.exists(worker.WORKER_PY) and self._ready()[0]):
            self.skipTest("no worker venv or no separation model on this machine")
        import models
        if not models.verify("ced-base", deep=False)[0]:
            self.skipTest("no sound listener on this machine")
        worker.run_fill = self._run_fill
        soundfill.model_ready = self._ready
        soundfill.listener_ready = lambda: (models.model_path("ced-base"), "")
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual(soundfill.scene_summary(rec)["kept"], 1, rec["scenes"])
        ok, rep, _stages = self.check(self.out, rec)
        self.assertTrue(ok, rep)


# The words' own tests are test_soundfill's: only what a scene adds is run here.
for _name in [n for n in dir(test_soundfill.RealFfmpeg) if n.startswith("test_")]:
    if _name not in RealFfmpeg.__dict__:
        setattr(RealFfmpeg, _name, None)


def fake_violent_worker(hit=(10.5, 11.0), broken=None, lost=False, loud=False):
    """The worker's protocol for a very violent scene whose sound is on: `hit` (seconds) is the
    only thing changed, everything else is given back as the film has it. `broken`: it could
    not be made, and is all given back. `lost`: and nothing says so. `loud`: the new sound of
    the hit is more than the codec can hold."""
    words = test_soundfill.fake_fill_worker(level_db=-30.0)

    def run(spec_json, out_json, **kw):
        with open(spec_json) as f:
            spec = json.load(f)
        if "scenes" not in spec:                 # asked for room tone alone
            return words(spec_json, out_json, **kw)
        c, job = len(spec["channels"]), spec["scenes"]
        frames = np.memmap(spec["pcm"], dtype="<f4", mode="r+").reshape(-1, c)
        film = np.fromfile(job["pcm"], "<f4").reshape(-1, c)
        scenes, beds, made = [], [], []
        for i, s in enumerate(job["spans"]):
            quiet = np.flatnonzero(~frames[s["lo"]:s["hi"]].any(axis=1)) + s["lo"]
            a, b = int(quiet[0]), int(quiet[-1]) + 1
            row = dict(s, why=broken or "", info=[], back=[], holes=[])
            scenes.append(row)
            if lost:
                continue
            base = job["ranges"][0][0]
            frames[a:b] = film[a - base:b - base]
            p, q = int(hit[0] * SR), int(hit[1] * SR)
            row["back"] = [[a, b]] if broken else [[a, p], [q, b]]
            if not broken:
                new = (test_soundfill._noise(q - p, c, -25.0, 5) if loud else _room(q - p, c, -30.0, p))
                new[:, 3] = 0.0                  # the bass speaker rests under a hit (softscene.py)
                frames[p:q] = new.astype("<f4")
                made.append(np.array(frames[p:q]))
                beds.append({"scene": i, "lo": p, "hi": q, "at": [p, q], "filled": True, "why": ""})
        frames.flush()
        del frames
        ok, path = words(spec_json, out_json, **kw)
        with open(path) as f:
            doc = json.load(f)
        written = os.path.getsize(spec["fills"]) // (4 * c)
        with open(spec["fills"], "ab") as keep:
            for b, block in zip(beds, made):
                b["offset"], written = written, written + len(block)
                keep.write(block.tobytes())
        with open(out_json, "w") as f:
            json.dump(dict(doc, schema=2, scenes=scenes, beds=beds), f)
        return True, out_json
    return run


class ViolentRealFfmpeg(test_soundfill.RealFfmpeg):
    """A very violent scene (8 to 13 s) whose sound plays today, a word muted in it at 12 s,
    a shot at 10.5, and a muted scene after it that stays silent."""

    WORDS = [(2.0, 3.0), (12.0, 12.4)]
    FULL = [(15.0, 17.0)]
    SCENES = [(8.0, 13.0, "violent")]

    def setUp(self):
        super(ViolentRealFfmpeg, self).setUp()
        worker.run_fill = fake_violent_worker()
        for name, answer in (("listener_ready", ("/ced.onnx", "")), ("softener_ready", (True, ""))):
            self.addCleanup(setattr, soundfill, name, getattr(soundfill, name))
            setattr(soundfill, name, lambda answer=answer: answer)

    def track(self, scenes=None, **kw):
        return super(ViolentRealFfmpeg, self).track(scenes=self.SCENES if scenes is None else scenes, **kw)

    def check(self, path, rec):
        return muteqc.check(path, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec)

    def heard(self, path, a, b):
        r = subprocess.run([self.ff, "-v", "error", "-i", path, "-f", "f32le", "-"], capture_output=True)
        x = np.frombuffer(r.stdout, "<f4").reshape(-1, 6)
        return x[int(a * SR) + 256:int(b * SR) + 256]

    def film(self, rec, a, b):
        x = np.fromfile(rec["film"], "<f4").reshape(-1, 6)
        lo = rec["film_ranges"][0][0] * soundfill.FRAME
        return x[int(a * SR) - lo:int(b * SR) - lo]

    def alike(self, x, y):
        return float((x * y).sum() / np.sqrt((x ** 2).sum() * (y ** 2).sum()))

    def test_only_the_shot_is_another_sound_and_the_gate_passes_it(self):
        rec, why = self.track()
        self.assertEqual(why, "")
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            spec = json.load(f)
        self.assertEqual(spec["muted"], [[720000, 816000]])
        self.assertEqual(spec["scenes"]["spans"],
                         [{"lo": 384000, "hi": 624000, "kind": "violent", "on": True}])
        self.assertEqual(os.path.basename(spec["scenes"]["splitter"]), "splitter")
        self.assertGreater(self.alike(self.heard(self.out, 8.5, 10.4), self.film(rec, 8.5, 10.4)), 0.98)
        self.assertLess(self.alike(self.heard(self.out, 10.55, 10.95), self.film(rec, 10.55, 10.95)), 0.1)
        ok, rep = self.check(self.out, rec)
        self.assertTrue(ok, rep)
        self.assertEqual(soundfill.scene_summary(rec, soundfill.VIOLENT)["kept"], 1)
        self.assertEqual(soundfill.scene_summary(rec)["of"], 0)

    def test_a_gun_in_the_scene_is_told_to_the_worker(self):
        self.track(scenes=[(8.0, 13.0, "violent", True)])
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            self.assertEqual(json.load(f)["scenes"]["spans"],
                             [{"lo": 384000, "hi": 624000, "kind": "violent", "on": True, "gun": True}])

    def test_what_cannot_be_proven_has_the_films_own_sound_again(self):
        self.refused_twice()
        worker.run_fill = fake_violent_worker(loud=True)
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual([b["filled"] for b in rec["beds"]], [False])
        self.assertGreater(self.alike(self.heard(self.out, 10.55, 10.95), self.film(rec, 10.55, 10.95)), 0.98)
        self.assertTrue(all(g["filled"] for g in rec["gaps"]))        # and no word is touched by it
        ok, rep = self.check(self.out, rec)
        self.assertTrue(ok, rep)
        self.assertEqual(soundfill.scene_summary(rec, soundfill.VIOLENT)["kept"], 0)

    def test_a_scene_that_could_not_be_made_plays_as_it_does_today(self):
        worker.run_fill = fake_violent_worker(broken="no memory")
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertGreater(self.alike(self.heard(self.out, 8.5, 11.9), self.film(rec, 8.5, 11.9)), 0.98)
        self.assertEqual(soundfill.scene_summary(rec, soundfill.VIOLENT)["left"], {"no memory": 1})

    def test_a_played_scene_is_never_left_silent_without_a_reason(self):
        """It is muted in the file the worker is given. Were it not given back, an edition whose
        scene plays today would lose its sound with nothing to say so: the track is then made
        again with that scene left alone, as it plays today."""
        worker.run_fill = fake_violent_worker(lost=True)
        rec, why = self.track()
        self.assertEqual(why, "")
        today = self.heard(self.plain(), 8.5, 11.9)
        self.assertGreater(self.alike(self.heard(self.out, 8.5, 11.9), today), 0.98)
        self.assertIn("without its sound", str(soundfill.scene_summary(rec, soundfill.VIOLENT)["left"]))
        self.assertTrue(all(g["filled"] for g in rec["gaps"]))

    def test_with_no_splitter_it_plays_as_it_does_today_and_a_muted_one_is_silent(self):
        soundfill.softener_ready = lambda: (False, "the film-sound splitter is not here")
        worker.run_fill = test_soundfill.fake_fill_worker(level_db=-30.0)
        self.FULL = [(8.0, 10.0), (15.0, 17.0)]
        rec, why = self.track(scenes=[(8.0, 10.0, "violent"), (10.0, 13.0, "violent")], full=self.FULL)
        self.assertEqual(why, "")
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            spec = json.load(f)
        self.assertNotIn("scenes", spec)
        self.assertEqual(spec["muted"], [[384000, 480000], [720000, 816000]])
        self.assertEqual(soundfill.scene_summary(rec, soundfill.VIOLENT)["left"],
                         {"the film-sound splitter is not here": 2})
        self.assertTrue(self.heard(self.out, 10.6, 11.9).any())
        ok, rep = self.check(self.out, rec)
        self.assertTrue(ok, rep)


for _name in [n for n in dir(test_soundfill.RealFfmpeg) if n.startswith("test_")]:
    if _name not in ViolentRealFfmpeg.__dict__:
        setattr(ViolentRealFfmpeg, _name, None)


def _m(mid, category, label, a, b, decision, **kw):
    return dict({"id": mid, "category": category, "label": label, "start_frame": a, "end_frame": b,
                 "decision": decision}, **kw)


class StoryTests(unittest.TestCase):
    """What the made sound tells of what happened, and what it does not."""

    def rec(self, **over):
        e = lambda s, name, now: {"at": int(s * 48000), "name": name, "now": now}
        return dict({"rate": 48000, "scenes": [
            {"lo": 0, "hi": 480000, "kind": "sex", "on": False, "why": "", "info": [
                {"events": [e(2, "phone", "made")]}, {"events": [e(6, "door", "lost")]}]},
            {"lo": 960000, "hi": 1440000, "kind": "violent", "on": False, "why": "no memory", "info": []},
            {"lo": 1500000, "hi": 1600000, "kind": "violent", "on": True, "why": "no memory", "info": []}]},
            **over)

    def test_every_sound_is_named_with_its_second(self):
        got = soundfill.story(self.rec())
        self.assertEqual(got[:2], [{"at": 2.0, "name": "phone", "now": "made", "scene": 0},
                                   {"at": 6.0, "name": "door", "now": "lost", "scene": 0}])

    def test_a_muted_scene_nobody_could_make_lost_all_of_its_sounds(self):
        self.assertEqual(soundfill.story(self.rec())[2:], [
            {"at": 20.0, "to": 30.0, "name": "everything", "now": "lost", "scene": 1, "why": "no memory"}])
        self.assertEqual(soundfill.story(None), [])

    def test_a_piece_the_gate_took_back_lost_what_was_in_it(self):
        """Refused once it is noise of its own colour, twice it is silence: no phone rings in either.
        In a scene that plays it is the film's own sound that came back."""
        bed = lambda i, a, b, **k: dict({"scene": i, "at": [a * 48000, b * 48000], "filled": True}, **k)
        rec = self.rec()
        rec["scenes"][0]["info"][1]["events"][0]["now"] = "own"
        for how in ({"softer": True}, {"filled": False}):
            got = soundfill.story(dict(rec, beds=[bed(0, 0, 4), bed(0, 4, 10, **how)]))
            self.assertEqual([e["now"] for e in got[:2]], ["made", "lost"], how)
        rec["scenes"][0]["on"] = True
        got = soundfill.story(dict(rec, beds=[bed(0, 0, 4, filled=False), bed(0, 4, 10, softer=True)]))
        self.assertEqual([e["now"] for e in got[:2]], ["own", "lost"])

    def test_a_scene_half_made_lost_the_other_half(self):
        rec = self.rec()
        beds = [{"scene": 1, "at": [960000, 1200000], "filled": True},
                {"scene": 1, "at": [1200000, 1440000], "filled": True, "cover": "no memory"}]
        lost = soundfill.story(dict(rec, beds=beds))[2]
        self.assertEqual((lost["name"], lost["at"], lost["to"]), ("everything", 25.0, 30.0))

    def test_the_report_says_what_was_lost_and_where(self):
        import pass2
        info = {"filled": 1, "of": 1, "left": {}, "by": "M", "story": soundfill.story(self.rec())}
        line = pass2.fill_line(info)
        self.assertIn("2 sound(s) of the story lost (door 0:00:06, everything 0:00:20)", line)
        self.assertNotIn("story", pass2.fill_line(dict(info, story=[])))

    def test_the_library_goes_to_every_scene_and_is_in_the_identity(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.addCleanup(setattr, soundfill, "SOUNDS_DIR", soundfill.SOUNDS_DIR)
        soundfill.SOUNDS_DIR = d
        ask = lambda: soundfill.worker_spec("/p", ["FC"], [], [], "/f", scenes=[(0, 9, "sex")], film="/s",
                                            film_ranges=[(0, 1)], listener="/c")["scenes"]
        self.assertNotIn("sounds", ask())
        without = soundfill.identity(listener="/c.onnx")
        with open(os.path.join(d, soundfill.SOUNDS_FILE), "w") as f:
            f.write('{"sounds": []}')
        self.assertEqual(ask()["sounds"], d)
        self.assertNotIn("splitter", ask())
        one = soundfill.identity(listener="/c.onnx")
        with open(os.path.join(d, soundfill.SOUNDS_FILE), "w") as f:
            f.write('{"sounds": [1]}')
        self.assertEqual(len({without, one, soundfill.identity(listener="/c.onnx")}), 3)


class WhichScenesTests(unittest.TestCase):
    """At 24 frames a second, so a frame is a second's 24th."""

    def scenes(self, *moments):
        import pass2
        return pass2.remade_scenes({"moments": list(moments)}, "24/1")

    def test_a_muted_sex_scene_is_and_so_is_a_muted_bare_body(self):
        self.assertEqual(self.scenes(
            _m("a", "sexual", None, 240, 480, "blackout+mute"),
            _m("b", "nudity", "Sex", 960, 1200, "blackout+mute"),
            _m("c", "nudity", "Nudity & Immodesty", 1440, 1680, "blackout+mute")),
            [(10.0, 20.0, "sex"), (40.0, 50.0, "sex"), (60.0, 70.0, "sex")])

    def test_a_scene_that_keeps_its_sound_is_not_touched(self):
        self.assertEqual(self.scenes(_m("a", "nudity", "Nudity & Immodesty", 240, 480, "blackout"),
                                     _m("b", "nudity", "Sex", 960, 1200, "pending")), [])

    def test_a_stretch_whose_sound_alone_vidangel_takes_under_sex(self):
        """It rides in the word lane and is no word: a word is filled from the sound round
        it, and this is a scene."""
        import pass2
        tag = _m("a", "language", "Sex", 240, 480, "mute", vidangel={"tags": [1], "sound_only": True})
        word = _m("w", "language", "profanity", 960, 972, "mute")
        self.assertEqual(self.scenes(tag, word), [(10.0, 20.0, "sex")])
        sm = {"moments": [tag, word]}
        self.assertEqual([m["id"] for m in pass2.word_mutes(sm)], ["w"])
        self.assertEqual([m["id"] for m in pass2.approved_mutes(sm)], ["a", "w"])

    def test_any_other_muted_scene_has_its_background_too(self):
        """Every mute has some sound in it. A drug scene in which
        nobody speaks is muted: the people go, and whatever is violent, and the room stays."""
        self.assertEqual(self.scenes(
            _m("a", "violence", "Drugs & Alcohol", 240, 480, "blackout+mute"),
            _m("b", "violence", "Medical & Body Process", 960, 1200, "blackout")), [(10.0, 20.0, "other")])

    def test_where_it_overlaps_a_sex_scene_the_sex_scene_has_it(self):
        self.assertEqual(self.scenes(
            _m("a", "nudity", "Sex", 240, 1200, "blackout+mute"),
            _m("b", "violence", "Medical & Body Process", 480, 720, "blackout+mute"),
            _m("c", "nudity", "Nudity & Immodesty", 1100, 1300, "blackout+mute")),
            [(10.0, 1300 / 24.0, "sex+violent")])

    def test_a_scrap_of_a_scene_is_no_scene(self):
        self.assertEqual(self.scenes(
            _m("a", "nudity", "Sex", 240, 500, "blackout+mute"),
            _m("b", "violence", "Medical & Body Process", 252, 510, "blackout+mute")),
            [(10.0, 500 / 24.0, "sex+violent")])

    def violent(self, *moments, **kw):
        import pass2
        return pass2.remade_scenes({"moments": list(moments), "vidangel": {"rating": kw.get("rating", "R")}},
                                   "24/1")

    def test_a_very_violent_scene_is_muted_or_not(self):
        """The same mood, less violence. Most of them play, because somebody speaks."""
        on = _m("a", "violence", "Graphic Violence", 240, 480, "blackout")
        off = _m("b", "violence", "Graphic Violence", 960, 1200, "blackout+mute")
        self.assertEqual(self.violent(on, off), [(10.0, 20.0, "violent"), (40.0, 50.0, "violent")])
        # Whatever the film is rated and whatever the heading (2026-12-29): a mild one was the film's own until then.
        self.assertEqual(self.violent(on, off, rating="PG-13"), self.violent(on, off))
        self.assertEqual(self.violent(_m("c", "violence", "Non-graphic Violence", 240, 480, "blackout")), [(10.0, 20.0, "violent")])
        self.assertEqual(self.violent(
            _m("d", "violence", "Medical & Body Process", 960, 1200, "blackout"),
            _m("e", "violence", "Drugs & Alcohol", 1300, 1400, "blackout"),
            _m("f", "violence", "Graphic Violence", 1500, 1600, "doesnt_count"),
            _m("g", "violence", "Graphic Violence", 1700, 1800, "pending")), [])

    def test_where_scenes_overlap_the_stricter_one_has_it(self):
        """A sex scene, then any other whose people go, then a muted violent one, then one that plays."""
        played = _m("a", "violence", "Graphic Violence", 240, 1200, "blackout")
        self.assertEqual(self.violent(
            played, _m("b", "violence", "Medical & Body Process", 480, 720, "blackout+mute")),
            [(10.0, 20.0, "violent"), (20.0, 30.0, "other"), (30.0, 50.0, "violent")])
        self.assertEqual(self.violent(played, _m("c", "nudity", "Sex", 480, 720, "blackout+mute")),
                         [(10.0, 20.0, "violent"), (20.0, 30.0, "sex+violent"), (30.0, 50.0, "violent")])
        self.assertEqual(self.violent(
            played, _m("d", "violence", "Graphic Violence", 480, 720, "blackout+mute")),
            [(10.0, 20.0, "violent"), (20.0, 30.0, "violent"), (30.0, 50.0, "violent")])

    def test_a_scene_with_a_gun_in_it_says_so(self):
        """Read off what VidAngel's people wrote of any moment in it: the listener is not always sure."""
        import pass2
        gun = _m("a", "violence", "Graphic Violence", 240, 480, "blackout")
        gun["vidangel"] = {"descriptions": ["Somebody fires a gun."]}
        fight = _m("b", "violence", "Graphic Violence", 960, 1200, "blackout+mute")
        fight["vidangel"] = {"descriptions": ["Two people fight."]}
        self.assertEqual(self.violent(gun, fight), [(10.0, 20.0, "violent", True), (40.0, 50.0, "violent")])
        inside = dict(gun, start_frame=1100, end_frame=1150, label="Non-graphic Violence")
        self.assertEqual(self.violent(fight, inside), [(40.0, 50.0, "violent", True)])
        sex = _m("c", "nudity", "Sex", 240, 480, "blackout+mute")
        self.assertEqual(self.violent(gun, sex), [(10.0, 20.0, "sex+violent")])     # nothing is shot in there
        with mock.patch.object(soundfill, "unmakeable", return_value=""):
            sm = {"moments": [gun, fight], "vidangel": {"rating": "R"}}
            self.assertEqual(pass2.remade_frames(sm, "24/1", "m"), [(240, 480), (960, 1200)])

    def test_where_no_shot_may_be_heard_each_row_says_what_stands_for_one(self):
        import pass2
        gun = _m("a", "violence", "Non-graphic Violence", 240, 480, "blackout")
        gun["vidangel"] = {"descriptions": ["A guard shoots the lock off a door."]}
        late = _m("b", "violence", "Graphic Violence", 400, 720, "blackout")
        late["vidangel"] = {"descriptions": ["Another guard is shot."]}
        fight, drug = _m("c", "violence", "Graphic Violence", 960, 1200, "blackout"), _m("d", "violence", "Drugs & Alcohol", 1300, 1400, "blackout+mute")
        sex = _m("e", "nudity", "Sex", 1500, 1700, "blackout+mute")
        rows = lambda **how: pass2.remade_scenes(dict({"moments": [gun, late, fight, drug, sex]}, **how), "24/1")
        want = [(10.0, 30.0, "violent", True, ((10.0, 20.0, "lock"), (400 / 24.0, 30.0, "thud"))),
                (40.0, 50.0, "violent", False, ()), (1300 / 24.0, 1400 / 24.0, "other", False, ()), (62.5, 1700 / 24.0, "sex")]
        self.assertEqual(rows(tier="G"), want)
        self.assertEqual(rows(tier="PG", no_shots=True), want)
        self.assertEqual(rows(tier="PG", plan={"set": {"shots": True}}), want, "a map from before it was written there")
        self.assertEqual(rows(tier="G", chosen={"shots": {"a": "clank", "b": "horse", "c": "chair"}})[0][4],
                         ((10.0, 20.0, "clank"), (400 / 24.0, 30.0, "thud")), "an answer counts where it was asked for and offered")
        self.assertEqual(rows(tier="G", chosen={"shots": None}), want)
        soft = [(10.0, 30.0, "violent", True), (40.0, 50.0, "violent"), (1300 / 24.0, 1400 / 24.0, "other"), (62.5, 1700 / 24.0, "sex")]
        for how in ({"tier": "PG"}, {"tier": "PG-13"}, {"tier": "G", "no_shots": False}, {}):
            self.assertEqual(rows(**how), soft, how)

    def test_the_chooser_is_asked_of_every_black_screen_with_a_shot_and_of_no_other(self):
        import pass2
        gun = _m("a", "violence", "Non-graphic Violence", 240, 480, "blackout")
        gun["vidangel"] = {"descriptions": ["A guard waits. A guard shoots the lock off a door."]}
        moments = [gun, _m("b", "violence", "Graphic Violence", 960, 1200, "blackout"), dict(gun, id="c", decision="keep")]
        (q,) = pass2.shot_questions({"moments": moments, "tier": "G"})
        self.assertEqual((q["id"], q["start_frame"], q["end_frame"], q["told"]), ("a", 240, 480, ["A guard shoots the lock off a door."]))
        self.assertEqual(q["answers"], shotsound.answers(gun))
        self.assertEqual(pass2.shot_questions({"moments": moments, "tier": "PG"}), [])
        self.assertEqual(pass2.shot_questions({"moments": moments, "tier": "G", "no_shots": False}), [])

    def test_the_worker_is_told_what_stands_for_a_shot(self):
        spec = lambda *more: soundfill.worker_spec("/p", ["FC"], [], [], "/f", film="/s", film_ranges=[(0, 1)], listener="/c",
                                                   scenes=[(0, 9, "violent", True, [], False) + more])["scenes"]["spans"][0]
        self.assertEqual(spec([(2, 5, "door")])["instead"], [[2, 5, "door"]])
        self.assertEqual(spec([])["instead"], [])
        self.assertNotIn("instead", spec(None))
        self.assertNotIn("instead", spec())

    def test_what_stands_for_a_shot_is_in_the_story(self):
        rec = {"rate": 10, "scenes": [{"lo": 0, "hi": 100, "on": True, "no_shots": True, "info": [{"events": [
            {"at": 20, "name": "shot", "now": "other", "as": "door"}, {"at": 60, "name": "shot", "now": "other", "as": "thud"}]}]}],
               "beds": [{"scene": 0, "at": [50, 70], "filled": False, "why": "x"}]}
        self.assertEqual(soundfill.story(rec), [{"at": 2.0, "name": "shot", "now": "other", "as": "door", "scene": 0},
                                                {"at": 6.0, "name": "shot", "now": "lost", "scene": 0}])

    def test_a_piece_the_gate_refuses_never_brings_the_shot_back(self):
        """What is refused in a scene that plays is the film's own again, and the shot was in it."""
        with tempfile.TemporaryDirectory() as d:
            pcm, film = os.path.join(d, "p"), os.path.join(d, "f")
            size = 4 * soundfill.FRAME
            for quiet in (True, False):
                np.full((size, 1), 0.25, "<f4").tofile(pcm)
                np.full((size, 1), 0.5, "<f4").tofile(film)
                a, b = soundfill.FRAME, 2 * soundfill.FRAME
                rec = {"channels": ["FC"], "film": film, "film_ranges": [[0, 4]], "gaps": [], "fills": os.path.join(d, "x"),
                       "scenes": [dict({"lo": 0, "hi": size, "on": True}, **({"no_shots": True} if quiet else {}))],
                       "beds": [{"scene": 0, "lo": a, "hi": b, "at": [a, b], "offset": 0, "filled": True, "why": ""}]}
                self.assertEqual(soundfill.unfill(pcm, rec, [0]), 1)
                self.assertEqual(set(np.fromfile(pcm, "<f4")[a:b]), {0.0 if quiet else 0.5})

    def test_the_worker_is_told_of_the_gun(self):
        spec = lambda *more: soundfill.worker_spec("/p", ["FC"], [], [], "/f", film="/s", film_ranges=[(0, 1)], listener="/c",
                                                   scenes=[(0, 9, "violent", True, []) + more])["scenes"]["spans"]
        self.assertEqual(spec(True), [{"lo": 0, "hi": 9, "kind": "violent", "on": True, "gun": True}])
        self.assertEqual(spec(False), spec())
        self.assertNotIn("gun", spec()[0])

    def test_the_render_asks_for_them(self):
        import inspect
        import pass2
        src = inspect.getsource(pass2.run)
        self.assertIn("spans = mute_spans(word_mutes(sm), rate)", src)
        self.assertIn("remade_scenes(sm, rate)", src)


class TrackTests(unittest.TestCase):
    """What pass2.sound_track asks and says when a film has scenes to make again."""

    def make(self, spans=(), scenes=((8.0, 13.0, "sex"),), answer=None):
        import pass2
        asked, ran = [], []
        with mock.patch.object(pass2.soundfill, "track",
                               side_effect=lambda *a, **k: (asked.append((a, k)), answer)[1]), \
                mock.patch.object(pass2.procs, "run_capture",
                                  side_effect=lambda cmd, **k: (ran.append(cmd), mock.Mock(
                                      aborted=False, returncode=0, stderr=""))[1]), \
                mock.patch.object(pass2.progress, "note"):
            got = pass2.sound_track("/f.mkv", 0, {"channel_layout": "5.1", "channels": 6}, list(spans),
                                    [(8.0, 13.0)], "24/1", "/w", "/w/a.eac3", fill="M/r2",
                                    scenes=list(scenes))
        return got, asked, ran

    REC = {"gaps": [], "scenes": [{"lo": 0, "hi": 96000, "kind": "sex", "why": ""},
                                  {"lo": 96000, "hi": 192000, "kind": "sex", "why": "no memory"}],
           "beds": [{"scene": 0, "at": [0, 72000], "filled": True}], "identity": "M/r2", "rate": 48000}

    def test_a_film_with_a_scene_and_no_muted_word_is_asked_for(self):
        (err, fills, info), asked, ran = self.make(answer=(self.REC, ""))
        self.assertEqual((err, ran), (None, []))
        self.assertIs(fills, self.REC)
        self.assertEqual(asked[0][1]["scenes"], [(8.0, 13.0, "sex")])
        self.assertEqual(info["scenes"], {"kept": 1, "of": 2, "silent_s": 2.5, "left": {"no memory": 1}})

    SHOT = (20.0, 24.0, "violent", True, ((20.0, 24.0, "door"),))

    def silent(self, ran):
        """Is that scene off in the plain track?"""
        return "20.000" in " ".join(ran[-1]) or "between(t,20" in " ".join(ran[-1])

    def test_where_no_shot_may_be_heard_and_nothing_can_be_made_the_scene_is_silent(self):
        got, _asked, ran = self.make(scenes=(self.SHOT,), answer=(None, "no memory"))
        self.assertEqual(got[2]["fallback"], "no memory")
        self.assertTrue(self.silent(ran), ran)
        for calm in (self.SHOT[:4], self.SHOT[:3] + (False, ())):
            self.assertFalse(self.silent(self.make(scenes=(calm,), answer=(None, "no memory"))[2]), calm)

    def test_nor_is_it_left_to_a_machine_that_cannot_make_one(self):
        with mock.patch.object(soundfill, "unmakeable", return_value="no splitter"):
            _got, asked, _ran = self.make(scenes=(self.SHOT, (8.0, 13.0, "sex")), answer=(self.REC, ""))
        self.assertEqual(asked[0][1]["scenes"], [(8.0, 13.0, "sex")])
        self.assertEqual(asked[0][0][4], [(8.0, 13.0), (20.0, 24.0)])

    def test_the_report_says_what_stands_for_the_shots(self):
        import pass2
        info = {"filled": 1, "of": 1, "by": "M", "left": {}, "story": [
            {"at": 3242.0, "name": "shot", "now": "other", "as": "thud"}, {"at": 10.0, "name": "shot", "now": "softer"}]}
        self.assertTrue(pass2.fill_line(info).endswith("; 1 shot(s) told by another sound (thud 0:54:02)"), pass2.fill_line(info))

    def test_with_neither_the_plain_track_is_made(self):
        _got, asked, ran = self.make(scenes=())
        self.assertEqual((asked, len(ran)), ([], 1))

    def test_the_report_says_how_many_scenes_keep_their_background(self):
        import pass2
        info = {"filled": 3, "of": 3, "by": "M", "left": {},
                "scenes": {"kept": 2, "of": 3, "silent_s": 12.0, "left": {"no memory": 1}}}
        self.assertEqual(pass2.fill_line(info),
                         "3 of 3 muted word(s) filled from the sound round them by M; 2 of 3 muted "
                         "scene(s) keep their background (12.0s of them silent; 1 no memory)")
        info = {"filled": 0, "of": 0, "by": "M", "left": {},
                "scenes": {"kept": 1, "of": 1, "silent_s": 0.0, "left": {}}}
        self.assertEqual(pass2.fill_line(info), "1 of 1 muted scene(s) keep their background, by M")

    def test_and_how_many_very_violent_ones_have_milder_sounds(self):
        import pass2
        none = {"kept": 0, "of": 0, "silent_s": 0.0, "left": {}}
        violent = {"kept": 6, "of": 7, "silent_s": 0.0, "left": {"no memory": 1}}
        self.assertEqual(
            pass2.fill_line({"filled": 3, "of": 3, "by": "M", "left": {}, "scenes": none, "violent": violent}),
            "3 of 3 muted word(s) filled from the sound round them by M; 6 of 7 violent "
            "scene(s) have milder sounds (1 no memory)")
        self.assertEqual(
            pass2.fill_line({"filled": 0, "of": 0, "by": "M", "left": {},
                             "scenes": {"kept": 1, "of": 1, "silent_s": 0.0, "left": {}}, "violent": violent}),
            "1 of 1 muted scene(s) keep their background; 6 of 7 violent scene(s) have milder "
            "sounds (1 no memory), by M")


class EditionCheckTests(unittest.TestCase):
    def test_a_scene_with_its_background_is_held_to_it_and_not_to_silence(self):
        import editioncheck
        rec = RecordTests().rec()
        heard, asked = [], []

        def listen(_path, a, b):
            heard.append((a, b))
            return -110.0

        def proof(path, _rec):
            asked.append(path)
            return {"bad": [], "bad_count": 0, "worst_residual_db": -40.0, "worst_leak_db": -80.0}, None
        ok, rep = editioncheck.check("/s", "/e", [], RecordTests.WORDS, RecordTests.FULL, "24/1", 1,
                                     read=lambda p, n: b"\x50" * 4, listen=listen, say=lambda s: None,
                                     fills=rec, proof=proof)
        self.assertTrue(ok, rep)
        self.assertEqual((rep["scene_mutes"], len(heard), asked), (1, 1, ["/e"]))
        self.assertIn("1 scene", rep["sound"])


class IdentityTests(unittest.TestCase):
    def test_an_edition_says_who_listened(self):
        """Without the listener no scene is made, so the same film comes out different."""
        self.addCleanup(setattr, soundfill, "softener_ready", soundfill.softener_ready)
        soundfill.softener_ready = lambda: (False, "the film-sound splitter is not here")
        self.addCleanup(setattr, soundfill, "SOUNDS_DIR", soundfill.SOUNDS_DIR)
        soundfill.SOUNDS_DIR = "/nowhere"
        with_it = soundfill.identity("/nowhere", listener="/m/ced-base.onnx")
        self.assertEqual(with_it, "none/r%d/ced-base" % soundfill.FILL_REV)
        self.assertNotEqual(with_it, soundfill.identity("/nowhere", listener=None))


if __name__ == "__main__":
    unittest.main()
