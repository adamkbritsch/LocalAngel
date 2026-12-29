"""The generated voices, mixed into the scenes whose own sound is off (decided 2026-12-28:
a caption nobody is heard to say is said, in that character's voice). voices.py makes them before the picture; this is their place in the sound, and
that they are heard whatever else of a scene's sound could or could not be made: a line that is
spoken is no longer printed."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it
import numpy as np

import muteqc
import soundfill
import test_scenesound
import test_soundfill
import worker
from test_soundfill import _room

SR = soundfill.RATE


def voice(n, seed=3, level_db=-12.0):
    """Something no film here has in it: a hummed note that comes and goes."""
    t = np.arange(n) / float(SR)
    y = sum(np.sin(2 * np.pi * f * t + seed) for f in (220, 440, 660, 1320)) / 4.0
    return (y * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t)) * 10 ** (level_db / 20.0)).astype("<f4")


class LagTests(unittest.TestCase):
    def test_a_sustained_note_that_swells_is_found_where_it_is(self):
        """The loudest agreement is not the best one: a note agrees with itself a few of its
        own periods away, and there more of a swell can fall in the window (a hum read 655
        samples off, 2026-12-28)."""
        y, reach = np.zeros((3 * SR, 1)), soundfill.LAG_REACH
        y[SR:2 * SR, 0] = voice(SR)
        for lo, hi in ((1.05, 1.97), (1.05, 1.5), (1.5, 1.97)):
            a, b = int(lo * SR), int(hi * SR)
            lag, sure = soundfill.best_lag(y[a - reach - 256:b + reach - 256], y[a:b], reach)
            self.assertEqual(lag, 256)
            self.assertGreater(sure, 0.999)


class Voiced(test_soundfill.RealFfmpeg):
    """20 s of 7.1: a word muted at 2 and one at 10, a sex scene from 8 to 13 s, a scene that
    stays silent from 15 to 17 s."""

    WORDS = [(2.0, 3.0), (10.0, 10.4)]
    FULL = [(8.0, 13.0), (15.0, 17.0)]
    SCENES = [(8.0, 13.0, "sex")]

    def setUp(self):
        super(Voiced, self).setUp()
        worker.run_fill = test_scenesound.fake_scene_worker()
        self.addCleanup(setattr, soundfill, "listener_ready", soundfill.listener_ready)
        soundfill.listener_ready = lambda: ("/ced.onnx", "")

    def lines(self, *spans, **more):
        """voices.ensure's answer for these spans (seconds)."""
        os.makedirs(os.path.join(self.d, "voice"), exist_ok=True)
        path, rows, at = os.path.join(self.d, "voice", "voices.f32"), [], 0
        with open(path, "wb") as f:
            for i, (a, b) in enumerate(spans):
                lo, hi = int(a * SR), int(b * SR)
                y = voice(hi - lo, i)
                f.write(y.tobytes())
                rows.append(dict({"id": "v%d" % i, "lo": lo, "hi": hi, "offset": at, "ok": True, "why": ""}, **more))
                at += hi - lo
        return {"sound": path, "rate": SR, "samples": at, "lines": rows}

    def track(self, *spans, **kw):
        more = {"kind": kw.pop("kind")} if "kind" in kw else {}
        lines = kw.pop("lines", None) or self.lines(*spans, **more)
        kw.setdefault("scenes", self.SCENES)
        return super(Voiced, self).track(voices=lines, **kw)

    def check(self, rec, words=None):
        return muteqc.check(self.out, self.WORDS if words is None else words, self.FULL, [],
                            ffmpeg=self.ff, fills=rec)

    def centre(self, a, b, col=2):
        r = subprocess.run([self.ff, "-v", "error", "-i", self.out, "-f", "f32le", "-"], capture_output=True)
        x = np.frombuffer(r.stdout, "<f4").reshape(-1, 6)
        return x[int(a * SR) + 256:int(b * SR) + 256, col]

    def heard(self, a, b, i=0):
        """How much of what the centre plays is this line (a correlation)."""
        x, y = self.centre(a, b), voice(int(b * SR) - int(a * SR), i)
        return float((x * y).sum() / np.sqrt((x ** 2).sum() * (y ** 2).sum() + 1e-20))


class RealFfmpeg(Voiced):
    def test_a_line_is_heard_in_a_scene_that_is_silent(self):
        rec, why = self.track((15.5, 16.5))
        self.assertEqual(why, "")
        self.assertGreater(self.heard(15.5, 16.5), 0.99)
        self.assertLess(np.abs(self.centre(15.5, 16.5, col=0)).max(), 1e-3)     # the centre alone
        self.assertLess(np.abs(self.centre(16.6, 16.9)).max(), 1e-3)
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)
        self.assertEqual(soundfill.voice_summary(rec), {"spoken": 1, "of": 1, "left": {}})
        ok, _rep = self.check(None)
        self.assertFalse(ok)

    def test_a_line_is_heard_over_a_scenes_own_background(self):
        rec, why = self.track((11.0, 12.5))
        self.assertEqual(why, "")
        self.assertGreater(self.heard(11.0, 12.5), 0.8)
        self.assertGreater(np.abs(self.centre(11.0, 12.5, col=0)).max(), 0.02)  # and the room goes on
        self.assertEqual(soundfill.scene_summary(rec)["kept"], 1)
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_a_line_over_a_muted_word_inside_a_scene(self):
        rec, why = self.track((9.5, 11.5))
        self.assertEqual(why, "")
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)
        self.assertTrue(all(g["filled"] for g in rec["gaps"]))

    def test_with_no_model_and_nobody_to_make_a_scene_the_lines_are_heard_all_the_same(self):
        """They are no longer printed: a line that fell away with the rest would be lost."""
        asked = []
        worker.run_fill = lambda *a, **k: (asked.append(a), (False, "it broke"))[1]
        for ready in ((True, ""), (False, "no separation model")):
            soundfill.model_ready = lambda model_dir=None, ready=ready: ready
            rec, why = self.track((11.0, 12.5), (15.5, 16.5))
            self.assertEqual(why, "")
            self.assertGreater(self.heard(11.0, 12.5), 0.99)
            self.assertGreater(self.heard(15.5, 16.5, 1), 0.99)
            self.assertEqual(soundfill.voice_summary(rec)["spoken"], 2)
            self.assertEqual([g["filled"] for g in rec["gaps"]], [False, False])
            self.assertIn("it broke", rec["gaps"][0]["why"])
            ok, rep = self.check(rec)
            self.assertTrue(ok, rep)
        self.assertEqual(len(asked), 3)          # the models, and each time the room alone

    def test_a_very_violent_scene_that_plays_is_never_silent_for_it(self):
        worker.run_fill = lambda *a, **k: (False, "it broke")
        rec, why = self.track((15.5, 16.5), scenes=[(5.0, 7.0, "violent")])
        self.assertEqual(why, "")
        self.assertGreater(np.abs(self.centre(5.2, 6.8)).max(), 0.01)

    def test_with_the_fill_switched_off_nobody_is_asked(self):
        worker.run_fill = lambda *a, **k: self.fail("asked")
        rec, why = self.track((15.5, 16.5), ask=False)
        self.assertEqual((why, soundfill.voice_summary(rec)["spoken"]), ("", 1))

    def test_a_background_that_cannot_be_proven_goes_and_the_line_over_it_stays(self):
        self.addCleanup(setattr, soundfill, "soften", soundfill.soften)
        soundfill.soften = lambda pcm, rec, indexes: list(indexes)          # made softer it is refused too
        whole = test_scenesound.fake_scene_worker(piece_s=5.0)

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
        rec, why = self.track((11.0, 12.5))
        self.assertEqual(why, "")
        self.assertFalse([b for b in rec["beds"] if b.get("scene") is not None][-1]["filled"])
        self.assertGreater(self.heard(11.0, 12.5), 0.99)
        self.assertEqual(soundfill.voice_summary(rec), {"spoken": 1, "of": 1, "left": {}})
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_a_line_where_the_film_is_heard_is_not_said_over_it(self):
        rec, why = self.track((15.5, 16.5), (5.0, 6.0), (16.8, 17.5))
        self.assertEqual(why, "")
        got = soundfill.voice_summary(rec)
        self.assertEqual((got["spoken"], got["of"], sum(got["left"].values())), (1, 3, 2))
        self.assertLess(abs(self.heard(5.0, 6.0, 1)), 0.2)

    def test_a_clean_word_is_heard_in_a_mute_with_the_picture_showing(self):
        """Every mute has some sound in it: the word in the
        character's voice, the film's own background under it."""
        for ask in (True, False):
            rec, why = self.track((2.0, 3.0), kind="word", ask=ask)
            self.assertEqual(why, "")
            self.assertGreater(self.heard(2.0, 3.0), 0.8)
            self.assertEqual(np.abs(self.centre(2.2, 2.8, col=0)).max() > 0.001, ask)   # and the room
            self.assertEqual(soundfill.voice_summary(rec), {"spoken": 1, "of": 1, "left": {}})
            ok, rep = self.check(rec)
            self.assertTrue(ok, rep)

    def test_a_word_longer_than_its_mute_is_not_said_over_the_film(self):
        rec, why = self.track((2.0, 3.2), (15.5, 16.5), kind="word")
        self.assertEqual(why, "")
        self.assertEqual(soundfill.voice_summary(rec)["left"], {soundfill.UNHEARD: 1})
        self.assertLess(abs(self.heard(2.0, 3.0)), 0.3)

    def test_the_mutes_are_counted_by_what_covers_them(self):
        rec, why = self.track((2.0, 3.0), (15.5, 16.5), kind="word")
        self.assertEqual(why, "")
        got = soundfill.mute_summary(rec)                       # of the last scene the line covers a half
        self.assertEqual((got["voice"], got["background"], got["silent"]), (1, 2, 1))
        rec, why = self.track((2.0, 3.0), kind="word", ask=False)
        got = soundfill.mute_summary(rec)
        self.assertEqual((got["voice"], got["background"], got["silent"]), (1, 0, 2))    # the scenes
        self.assertEqual(sum(got["why"].values()), 2)

    def test_a_line_that_was_not_made_or_is_not_all_there(self):
        lines = self.lines((15.2, 15.8), (16.0, 16.8))
        lines["lines"][0].update(ok=False, why="the words are not the line's")
        lines["lines"][1]["offset"] += 48
        rec, why = self.track(lines=lines)
        self.assertEqual(why, "")
        self.assertEqual(soundfill.voice_summary(rec)["spoken"], 0)
        self.assertEqual(soundfill.voice_summary(rec)["of"], 1)      # one was to be spoken

    def test_the_films_own_sound_under_a_line_is_refused(self):
        """The gate knows what the film had there, though the worker was never given it."""
        rec, _why = self.track((15.5, 16.5))
        row = [b for b in rec["beds"] if b.get("voice")][0]
        pcm = os.path.join(self.d, "again.f32")
        r = subprocess.run([self.ff, "-v", "error", "-y", "-i", self.out, "-f", "f32le", pcm], capture_output=True)
        self.assertEqual(r.returncode, 0)
        frames = np.fromfile(pcm, "<f4").reshape(-1, 6)[256:].copy()
        a, b = row["at"]
        taken = np.fromfile(rec["taken"], "<f4").reshape(-1, 6)
        at = soundfill.offset_in([tuple(x) for x in rec["taken_ranges"]], a)
        film = taken[at:at + b - a]
        self.assertGreater(np.abs(film).max(), 0.02)
        frames[a:b] += film * 10 ** (-20 / 20.0)
        frames.astype("<f4").tofile(pcm)
        r = subprocess.run(soundfill.build_encode_command(self.ff, pcm, rec["layout"], self.out), capture_output=True)
        self.assertEqual(r.returncode, 0)
        ok, rep = self.check(rec)
        self.assertFalse(ok)
        self.assertIn("the film's own sound", rep["error"])


class ReplacedTests(RealFfmpeg):
    """A shouted line of a very violent scene that plays, said again calmly: the worker takes the
    film's own line out, and only then is the new one said."""

    SCENES = [(5.0, 9.0, "violent")]
    FULL = [(15.0, 17.0)]
    WORDS = [(2.0, 3.0)]

    def setUp(self):
        super(ReplacedTests, self).setUp()
        self.addCleanup(setattr, soundfill, "softener_ready", soundfill.softener_ready)
        soundfill.softener_ready = lambda: (True, "")
        worker.run_fill = test_scenesound.fake_violent_worker(hit=(6.0, 7.5))

    def test_the_worker_is_told_which_line_is_said_again(self):
        lines = self.lines((6.2, 7.2), replaces=[[int(6.0 * SR), int(7.0 * SR)]])
        rec, why = self.track(lines=lines)
        self.assertEqual(why, "")
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            span = json.load(f)["scenes"]["spans"][0]
        self.assertEqual(span["replaced"], [[int(6.0 * SR), int(7.2 * SR)]])
        self.assertGreater(self.heard(6.2, 7.2), 0.8)
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_where_the_scene_was_not_made_the_films_own_line_is_heard(self):
        worker.run_fill = test_scenesound.fake_violent_worker(broken="no memory")
        rec, why = self.track(lines=self.lines((6.2, 7.2), replaces=[[int(6.0 * SR), int(7.0 * SR)]]))
        self.assertEqual(why, "")
        self.assertLess(abs(self.heard(6.2, 7.2)), 0.2)
        self.assertEqual(soundfill.voice_summary(rec)["spoken"], 0)


class MutedViolentTests(ReplacedTests):
    """The same scene, muted: its captions are lines, and the film's own voices are in its new sound."""

    FULL = [(5.0, 9.0), (15.0, 17.0)]

    def test_a_line_there_is_said_once(self):
        """The new sound of a violent scene keeps calm speech: a line spoken over it would be the
        same words twice, so the film's own go."""
        rec, why = self.track((6.2, 7.2))
        self.assertEqual(why, "")
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            span = json.load(f)["scenes"]["spans"][0]
        self.assertEqual(span["replaced"], [[int(6.2 * SR), int(7.2 * SR)]])
        self.assertGreater(self.heard(6.2, 7.2), 0.8)

    def test_where_the_scene_stays_silent_the_line_is_heard_all_the_same(self):
        worker.run_fill = lambda *a, **k: (False, "it broke")
        rec, why = self.track(lines=self.lines((6.2, 7.2), replaces=[[int(6.0 * SR), int(7.0 * SR)]]))
        self.assertEqual(why, "")
        self.assertGreater(self.heard(6.2, 7.2), 0.99)


class SentenceTests(Voiced):
    """docs/NEW-AUDIO.md: beside the dry voice, the whole sentence as it is heard, voice only."""

    SCENES, FULL = [], []
    WORDS = [(2.0, 3.0), (6.5, 6.8), (7.2, 7.5)]

    def two_words_of_one_sentence(self):
        lines = self.lines((6.5, 6.8), (7.2, 7.5), (2.0, 3.0), kind="word")
        for l in lines["lines"][:2]:
            l["around"] = [int(5.5 * SR), int(8.0 * SR)]
        return lines

    def kept(self):
        d = os.path.join(self.d, "voice")
        try:
            with open(os.path.join(d, soundfill.SENTENCES + ".json")) as f:
                return json.load(f), np.fromfile(os.path.join(d, soundfill.SENTENCES + ".f32"), "<f4")
        except OSError:
            return None, None

    def test_the_real_words_and_the_new_ones_in_their_places(self):
        lines = self.two_words_of_one_sentence()
        before = open(lines["sound"], "rb").read()
        rec, why = self.track(lines=lines)
        self.assertEqual(why, "")
        doc, y = self.kept()
        row, = doc["sentences"]
        self.assertEqual((row["lines"], row["lo"], row["hi"], row["offset"]), (["v0", "v1"], int(5.5 * SR), 8 * SR, 0))
        self.assertEqual((doc["rate"], doc["samples"], len(y)), (SR, len(y), int(2.5 * SR)))
        at = lambda a, b: y[int((a - 5.5) * SR):int((b - 5.5) * SR)]
        self.assertTrue(np.allclose(at(5.6, 6.4), 0.05) and np.allclose(at(6.9, 7.1), 0.05))
        self.assertTrue(np.allclose(at(6.5, 6.8), voice(len(at(6.5, 6.8)), 0), atol=1e-6))
        self.assertTrue(np.allclose(at(7.2, 7.5), voice(len(at(7.2, 7.5)), 1), atol=1e-6))
        self.assertEqual(open(lines["sound"], "rb").read(), before)               # the dry voice is left alone

    def test_without_the_voices_lifted_there_is_no_file_rather_than_half_a_sentence(self):
        self.track(lines=self.two_words_of_one_sentence())
        self.assertIsNotNone(self.kept()[0])
        rec, why = self.track(lines=self.two_words_of_one_sentence(), ask=False)
        self.assertEqual((why, self.kept()[0]), ("", None))
        self.assertEqual(soundfill.voice_summary(rec)["spoken"], 3)

    def test_a_sentence_whose_new_word_was_refused_is_left_out_and_the_next_keeps_its_own_voice(self):
        lines = self.lines((2.0, 3.6), (7.2, 7.5), kind="word")          # the first is too long for its mute
        lines["lines"][0]["around"], lines["lines"][1]["around"] = [SR, 5 * SR], [6 * SR, 8 * SR]
        rec, why = self.track(lines=lines)
        self.assertEqual(why, "")
        doc, y = self.kept()
        self.assertEqual([(r["lo"], r["offset"], r["lines"]) for r in doc["sentences"]], [(6 * SR, 0, ["v1"])])
        self.assertFalse(y[int(0.55 * SR):int(0.75 * SR)].any())         # 6.5 to 6.8, muted and not said again
        self.assertTrue(np.allclose(y[:int(0.4 * SR)], 0.05))

    def test_each_sentence_after_a_refused_one_has_its_own_voice(self):
        lines = self.lines((2.0, 3.6), (6.5, 6.8), (7.2, 7.5), kind="word")
        for l, around in zip(lines["lines"], ([SR, 5 * SR], [6 * SR, 7 * SR], [7 * SR, 8 * SR])):
            l["around"] = around
        rec, why = self.track(lines=lines)
        self.assertEqual(why, "")
        doc, y = self.kept()
        self.assertEqual([(r["offset"], r["lines"]) for r in doc["sentences"]], [(0, ["v1"]), (SR, ["v2"])])
        self.assertTrue(np.allclose(y[SR:SR + int(0.15 * SR)], 0.05))

    def test_with_no_separation_model_the_worker_is_not_asked_for_them(self):
        ask = lambda model: soundfill.worker_spec("/p", ["FC"], [(5, 9)], [], "/w/f", model, sentences=[(0, 20)])
        self.assertIn("sentences", ask("/m"))
        self.assertNotIn("sentences", ask(None))

    def test_a_voice_lands_on_its_own_film_sample_once_encoded(self):
        """The later step draws a mouth to the dry voice at the film sample in voices.json, so the
        track has to have it there: the codec's 256 samples late, everywhere the same, and
        nothing added by the mix."""
        spans = [(2.0, 3.0), (6.5, 6.8), (7.2, 7.5)]
        lines = self.lines(*spans, kind="word")
        rec, why = self.track(lines=lines)
        self.assertEqual(why, "")
        r = subprocess.run([self.ff, "-v", "error", "-i", self.out, "-f", "f32le", "-"], capture_output=True)
        x, reach = np.frombuffer(r.stdout, "<f4").reshape(-1, 6)[:, 2:3], 960
        for i, l in enumerate(lines["lines"]):
            y = voice(l["hi"] - l["lo"], i).reshape(-1, 1)
            lag, sure = soundfill.best_lag(x[l["lo"] - reach:l["hi"] + reach], y, reach)
            self.assertEqual(lag, 256, spans[i])
            self.assertGreater(sure, 0.8)

    def test_nothing_is_asked_for_when_no_line_says_what_it_belongs_to(self):
        self.track((2.0, 3.0), kind="word")
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            self.assertNotIn("sentences", json.load(f))
        self.assertIsNone(self.kept()[0])


class SaidAgainTests(Voiced):
    """A whole line said again in a scene nothing is wrong with, for the word muted in it
    (every mute has some sound in it): the film's own words before and after the mute go with it, the room stays, and the picture is showing."""

    SCENES, FULL = [], []
    WORDS = [(2.0, 3.0), (6.5, 6.8)]
    SAID = [[int(6.0 * SR), int(7.4 * SR)]]

    def setUp(self):
        super(SaidAgainTests, self).setUp()
        worker.run_fill = test_scenesound.fake_violent_worker(hit=(6.0, 7.6))

    def test_the_worker_is_asked_for_that_stretch_without_its_voice(self):
        rec, why = self.track(lines=self.lines((6.1, 7.6), kind="again", replaces=self.SAID))
        self.assertEqual(why, "")
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            span, = json.load(f)["scenes"]["spans"]
        self.assertEqual((span["lo"], span["hi"], span["kind"], span["on"]),
                         (6 * SR, int(7.6 * SR), "line", True))
        self.assertGreater(self.heard(6.1, 7.6), 0.8)
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)
        got = soundfill.mute_summary(rec)
        self.assertEqual((got["voice"], got["silent"]), (1, 0), got)
        # It is no scene of the film's: the report does not count it as one.
        self.assertEqual(soundfill.scene_summary(rec)["of"] + soundfill.scene_summary(rec, soundfill.VIOLENT)["of"], 0)

    def test_where_the_films_voice_cannot_be_taken_out_the_film_says_it(self):
        worker.run_fill = test_scenesound.fake_violent_worker(broken="its voice is still heard")
        rec, why = self.track(lines=self.lines((6.1, 7.6), kind="again", replaces=self.SAID))
        self.assertEqual(why, "")
        self.assertLess(abs(self.heard(6.1, 7.6)), 0.2)
        self.assertEqual(soundfill.voice_summary(rec)["left"], {"its voice is still heard": 1})
        ok, rep = self.check(rec)
        self.assertTrue(ok, rep)

    def test_which_lines_need_a_stretch_of_their_own(self):
        line = lambda a, b, *r: {"lo": int(a * SR), "hi": int(b * SR), "ok": True,
                                 "replaces": [[int(p * SR), int(q * SR)] for p, q in r]}
        ask = lambda *lines: soundfill.line_scenes(lines, [(20.0, 30.0, "violent")], [(40.0, 50.0)])
        self.assertEqual(ask(line(6.1, 7.6, (6.0, 7.4)), line(7.5, 9.0, (7.5, 8.0))), [(6.0, 9.0, "line")])
        self.assertEqual(ask(line(1, 2)), [])                              # nothing of the film's goes
        self.assertEqual(ask(line(22, 23, (22, 23))), [])                  # its scene does it
        self.assertEqual(ask(line(29, 31, (29, 31)), line(39, 41, (39, 41))), [])   # half in one: neither
        self.assertEqual(ask(line(42, 43, (42, 43))), [])


class TakenBackTests(unittest.TestCase):
    """soundfill.unfill with a line said over what goes."""
    N = 1000

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pcm, self.film = self.path("pcm.f32"), self.path("film.f32")
        self.write("pcm.f32", np.full((self.N, 1), 0.1))
        self.write("film.f32", np.full((soundfill.FRAME * 5, 1), 0.3))
        self.write("v.f32", np.full((self.N, 1), 0.5))
        self.write("fills.f32", np.full((self.N, 1), 0.1))

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write(self, name, x):
        x.astype("<f4").tofile(self.path(name))

    def rec(self, gaps=(), beds=(), on=False):
        row = lambda a, b, **k: dict({"at": [a, b], "lo": a, "hi": b, "offset": a, "filled": True, "why": ""}, **k)
        return {"channels": ["FC"], "fills": self.path("fills.f32"), "film": self.film,
                "film_ranges": [[0, 5]], "gaps": [row(*g) for g in gaps],
                "beds": [row(*b, scene=0) for b in beds],
                "scenes": [{"lo": 0, "hi": self.N, "kind": "violent", "on": on, "why": ""}]}

    def say(self, rec, lo, hi, replaces=None):
        line = {"id": "v0", "lo": lo, "hi": hi, "offset": 0, "ok": True}
        if replaces:
            line["replaces"] = replaces
        soundfill.say(self.pcm, rec, {"sound": self.path("v.f32"), "lines": [line]}, [(0, self.N)])

    def now(self):
        return np.fromfile(self.pcm, dtype="<f4")

    def test_a_word_that_goes_with_a_scenes_piece_leaves_the_line_over_it(self):
        rec = self.rec(gaps=[(200, 300)], beds=[(0, 200), (300, 1000)])
        self.say(rec, 100, 400)
        soundfill.unfill(self.pcm, rec, [1])
        x = self.now()
        self.assertTrue(np.allclose(x[:100], 0.0))
        self.assertTrue(np.allclose(x[100:300], 0.5), "the line alone, over the piece and the word")
        self.assertEqual(soundfill.voice_summary(rec), {"spoken": 1, "of": 1, "left": {}})

    def test_a_line_said_again_is_never_half_the_films_and_half_the_new_one(self):
        rec = self.rec(beds=[(200, 500), (500, 800)], on=True)
        self.say(rec, 520, 700, replaces=[[300, 680]])
        soundfill.unfill(self.pcm, rec, [0])
        x = self.now()
        self.assertTrue(np.allclose(x[200:800], 0.3), "the film's own line from end to end")
        self.assertEqual(soundfill.voice_summary(rec)["spoken"], 0)
        self.assertEqual([b["filled"] for b in rec["beds"]], [False, False])

    def test_of_two_lines_over_one_piece_neither_is_left_half_said(self):
        """The later line takes a piece back to the film that the earlier one is said over too."""
        rec = self.rec(beds=[(0, 300), (300, 600), (600, 1000)], on=True)
        lines = [{"id": n, "lo": a, "hi": b, "offset": 0, "ok": True, "replaces": [[a, b]]}
                 for n, a, b in (("first", 100, 400), ("second", 500, 700))]
        soundfill.say(self.pcm, rec, {"sound": self.path("v.f32"), "lines": lines}, [(0, self.N)])
        soundfill.unfill(self.pcm, rec, [2])
        self.assertTrue(np.allclose(self.now(), 0.3), "the film's own of both, from end to end")
        self.assertEqual([bool(l["why"]) for l in rec["lines"]], [True, True])

    def test_a_voice_that_is_taken_back_is_not_counted_as_heard(self):
        self.write("pcm.f32", np.zeros((9000, 1)))
        self.write("v.f32", np.full((5000, 1), 0.5))
        rec = self.rec(gaps=[(1000, 6000)])
        rec["scenes"], rec["gaps"][0]["filled"], rec["gaps"][0]["why"] = [], False, "x"
        soundfill.say(self.pcm, rec, {"sound": self.path("v.f32"), "lines": [
            {"id": "a", "lo": 1000, "hi": 6000, "offset": 0, "ok": True}]}, [(1000, 6000)])
        self.assertEqual(soundfill.mute_summary(rec)["voice"], 1)
        soundfill.unfill(self.pcm, rec, [1])
        self.assertFalse(self.now().any())
        self.assertEqual((soundfill.voice_summary(rec)["spoken"], soundfill.mute_summary(rec)["voice"],
                          soundfill.mute_summary(rec)["silent"]), (0, 0, 1))

    def test_a_mute_with_seconds_of_nothing_round_its_line_is_said_to_be_silent(self):
        rec = self.rec(gaps=[(0, 7 * 48000), (8 * 48000, 9 * 48000)])
        rec.update(scenes=[], rate=48000, lines=[{"lo": 48000, "hi": 3 * 48000, "why": ""},
                                                 {"lo": 8 * 48000, "hi": 9 * 48000 - 4800, "why": ""}])
        for g in rec["gaps"]:
            g["filled"], g["why"] = False, soundfill.UNPROVEN
        rec["beds"] = [{"scene": None, "at": [l["lo"], l["hi"]], "filled": True, "why": ""} for l in rec["lines"]]
        self.assertEqual(soundfill.mute_summary(rec),
                         {"voice": 1, "background": 0, "silent": 1, "why": {soundfill.UNPROVEN: 1}})

    def test_a_line_where_the_films_own_sound_is_on_touches_nothing(self):
        """Not left to the gate: what it takes back is silence, and here the film is playing."""
        rec = self.rec()
        self.write("pcm.f32", np.full((9000, 1), 0.1))
        soundfill.say(self.pcm, rec, {"sound": self.path("v.f32"), "lines": [
            {"id": "a", "lo": 100, "hi": 1900, "offset": 0, "ok": True},
            {"id": "b", "lo": 1900, "hi": 2900, "offset": 0, "ok": True}]}, [(0, 1900)])
        self.assertTrue(np.allclose(self.now(), 0.1))
        self.assertEqual((rec["beds"], [l["why"] for l in rec["lines"]]),
                         ([], [soundfill.NOT_WHOLE, soundfill.UNHEARD]))

    def test_a_word_a_little_longer_than_the_silence_is_cut_at_the_film(self):
        """A mute lands a few milliseconds late: the plan's first samples are the film's."""
        x = np.full((9000, 1), 0.1)
        x[3000:6000] = 0.0
        self.write("pcm.f32", x)
        self.write("v.f32", np.full((5000, 1), 0.5))
        rec = self.rec()
        soundfill.say(self.pcm, rec, {"sound": self.path("v.f32"), "lines": [
            {"id": "a", "kind": "word", "lo": 2800, "hi": 6300, "offset": 0, "ok": True}]}, [(2800, 6000)])
        now = self.now()
        self.assertTrue(np.array_equal(now[:3000], x[:3000, 0].astype("<f4")))
        self.assertTrue(np.array_equal(now[6000:], x[6000:, 0].astype("<f4")))
        self.assertTrue(np.allclose(now[3200:5800], 0.5))
        self.assertLess(now[3001], 0.05, "and it does not begin with a click")
        self.assertLess(now[5999], 0.05)
        self.assertEqual([b["at"] for b in rec["beds"]], [[3000, 6000]])

    def test_a_line_past_the_end_of_the_track_is_left_out_alone(self):
        rec = self.rec(beds=[(0, 1000)])
        self.write("v.f32", np.full((5000, 1), 0.5))
        soundfill.say(self.pcm, rec, {"sound": self.path("v.f32"), "lines": [
            {"id": "a", "lo": 1200, "hi": 1300, "offset": 0, "ok": True},
            {"id": "b", "lo": 100, "hi": 200, "offset": 0, "ok": True}]}, [(0, 5000)])
        self.assertEqual([bool(l["why"]) for l in rec["lines"]], [True, False])
        self.assertAlmostEqual(float(self.now()[150]), 0.6, places=5)


class TrackTests(unittest.TestCase):
    """What pass2.sound_track asks and says when a film has lines to be heard."""

    VOICES = {"sound": "/v.f32", "lines": [{"id": "v0", "lo": 0, "hi": 48000, "offset": 0, "ok": True},
                                           {"id": "v1", "lo": 0, "hi": 9, "ok": False, "why": "no"}]}
    REC = {"gaps": [], "scenes": [], "beds": [{"scene": None, "voice": "v0", "at": [0, 48000], "filled": True}],
           "lines": [{"id": "v0", "lo": 0, "hi": 48000, "why": ""}], "identity": "M/r3", "rate": 48000}

    def make(self, answer, fill="M/r3", voices=None, spans=()):
        from unittest import mock
        import pass2
        asked, ran = [], []
        with mock.patch.object(pass2.soundfill, "track",
                               side_effect=lambda *a, **k: (asked.append(k), answer)[1]), \
                mock.patch.object(pass2.procs, "run_capture",
                                  side_effect=lambda cmd, **k: (ran.append(cmd), mock.Mock(
                                      aborted=False, returncode=0, stderr=""))[1]), \
                mock.patch.object(pass2.progress, "note"):
            got = pass2.sound_track("/f.mkv", 0, {"channel_layout": "5.1", "channels": 6}, list(spans),
                                    [(0.0, 13.0)], "24/1", "/w", "/w/a.eac3", fill=fill,
                                    voices=self.VOICES if voices is None else voices)
        return got, asked, ran

    def test_a_film_with_lines_is_asked_for_them_with_the_fill_on_or_off(self):
        for fill in ("M/r3", None):
            (err, fills, info), asked, ran = self.make((self.REC, ""), fill)
            self.assertEqual((err, ran, len(asked)), (None, [], 1))
            self.assertIs(fills, self.REC)
            self.assertEqual((asked[0]["voices"], asked[0]["ask"]), (self.VOICES, bool(fill)))
            self.assertEqual(info["voices"], {"spoken": 1, "of": 1, "left": {}})
            self.assertEqual(bool(info.get("off")), not fill)

    def test_without_lines_nothing_changes(self):
        _got, asked, ran = self.make((self.REC, ""), None, voices={"lines": self.VOICES["lines"][1:]})
        self.assertEqual((asked, len(ran)), ([], 1))

    def test_lines_that_could_not_be_heard_are_said_to_be_lost(self):
        """They are not on the screen either: the report is the only place that can tell."""
        import pass2
        (_err, fills, info), _asked, ran = self.make((None, "no room on the disk"))
        self.assertEqual((fills, len(ran)), (None, 1))
        self.assertEqual(info["voices"], {"spoken": 0, "of": 1, "left": {"no room on the disk": 1}})
        self.assertIn("0 of 1 generated line(s) heard (1 no room on the disk): what is missing "
                      "is neither heard nor printed", pass2.fill_line(info))

    def test_the_report_says_what_covers_every_mute(self):
        """Every mute has some sound in it. Silent ones are
        named with why, whatever way the track was made."""
        import pass2
        (_e, _f, info), _asked, _ran = self.make((dict(self.REC, muted=[[0, 48000]]), ""), None)
        self.assertEqual(info["mutes"], {"voice": 1, "background": 0, "silent": 0, "why": {}})
        self.assertIn("mutes: 1 with a voice, 0 with background only, 0 silent", pass2.fill_line(info))
        (_e, _f, info), _asked, _ran = self.make((None, "no room on the disk"), spans=[(20.0, 20.5)])
        self.assertEqual(info["mutes"], {"voice": 0, "background": 0, "silent": 2, "why": {"no room on the disk": 2}})
        self.assertIn("2 silent (2 no room on the disk)", pass2.fill_line(info))
        (_e, _f, info), _asked, _ran = self.make((None, ""), None, voices={}, spans=[(20.0, 20.5)])
        self.assertEqual(info["mutes"]["why"], {"the fill is switched off": 2})

    def test_the_report_counts_them(self):
        import pass2
        self.assertEqual(
            pass2.fill_line({"off": True, "voices": {"spoken": 3, "of": 3, "left": {}}}),
            "muted words are plain silence, the fill is switched off in Settings; 3 of 3 generated line(s) heard")


for _cls in (Voiced, SentenceTests, RealFfmpeg, ReplacedTests, MutedViolentTests, SaidAgainTests):
    for _name in [n for n in dir(_cls) if n.startswith("test_")]:
        if _name not in _cls.__dict__:
            setattr(_cls, _name, None)
del _cls


if __name__ == "__main__":
    unittest.main()
