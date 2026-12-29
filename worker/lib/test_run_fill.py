# PARTS 3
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
        got, _s, _b = run_fill.run(self.spec([gap]), no_voice, lambda n, t: seen.append((n, t)))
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

    def test_a_fill_is_never_emptier_than_the_film_beside_it(self):
        """MEASURED 2026-12-29 on the first whole film made: beside talk without a pause the model
        files the room under the voice, and seven of 46 fills lay 20 dB and more under the film."""
        def all_voice(x, rate, pairs):                        # and hears no pause in it
            return x * 0.001, 0.1 * np.random.default_rng(8).standard_normal(x.shape)
        gap, other = (8 * SR, 11 * SR), (int(11.4 * SR), 18 * SR)
        x = self.film(28, [gap], seed=4)
        t = np.arange(len(x))
        x[:, 2] += (0.1 * np.random.default_rng(9).standard_normal(len(x)) * ((t % SR) < 0.85 * SR)).astype("<f4")
        x[gap[0]:gap[1]] = x[other[0]:other[1]] = 0.0        # another mute beside it is no room
        x.tofile(self.pcm)
        got, _s, _b = run_fill.run(self.spec([gap, other]), all_voice)
        self.assertTrue(got[0]["filled"])
        inside = self.after()[gap[0] + SR // 10:gap[1] - SR // 10].astype(np.float64)
        for c in (0, 2, 4):
            self.assertAlmostEqual(10 * np.log10((inside[:, c] ** 2).mean()), -45.0 + fillcore.TRIM_DB, delta=2.5)

    def test_it_never_writes_where_the_sound_is_not_off(self):
        """A mute the decode did not make (a filter that was dropped) must stay what the
        mute gate hears as a word: the fill never covers it."""
        gap, loud = (5 * SR, 6 * SR), (8 * SR, 9 * SR)
        before = self.film(14, [gap])
        got, _s, _b = run_fill.run(self.spec([gap, loud]), no_voice)
        after = self.after()
        self.assertTrue(np.array_equal(after[loud[0]:loud[1]], before[loud[0]:loud[1]]))
        self.assertEqual([(g["filled"], g["at"] is None) for g in got], [(True, False), (False, True)])
        self.assertIn("not off", got[1]["why"])

    def test_the_fill_goes_where_the_silence_is_not_where_it_was_planned(self):
        real = (5 * SR + 37, 6 * SR - 203)               # switched a few ms off the plan
        before = self.film(11, [real])
        got, _s, _b = run_fill.run(self.spec([(5 * SR, 6 * SR)]), no_voice)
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
        got, _s, _b = run_fill.run(self.spec([plan]), no_voice)
        self.assertEqual((got[0]["filled"], got[0]["at"]), (False, None))
        self.assertTrue(np.array_equal(self.after(), before))

    def test_the_slack_is_the_engines_number(self):
        real = (5 * SR + 1500, 6 * SR)                    # 31 ms late: past the usual 20
        self.film(11, [real])
        got, _s, _b = run_fill.run(self.spec([(5 * SR, 6 * SR)]), no_voice)
        self.assertFalse(got[0]["filled"])
        self.film(11, [real])
        got, _s, _b = run_fill.run(dict(self.spec([(5 * SR, 6 * SR)]), slack=2000), no_voice)
        self.assertTrue(got[0]["filled"])

    def test_a_muted_scene_is_never_filled_and_never_gone_by(self):
        gap, scene = (5 * SR, 6 * SR), (int(6.5 * SR), 20 * SR)
        self.film(24, [gap, scene])
        got, _s, _b = run_fill.run(self.spec([gap], muted=[scene]), no_voice)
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
        got, _s, _b = run_fill.run(self.spec([a, b]), split)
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
        got, _s, _b = run_fill.run(self.spec([gap]), loud_in_the_gap)
        inside = self.after()[gap[0] + SR // 10:gap[1] - SR // 10, 0].astype(np.float64)
        self.assertAlmostEqual(10 * np.log10(np.mean(inside ** 2)), -45.0 + fillcore.TRIM_DB, delta=2.5)
        self.assertTrue(got[0]["filled"])

    def test_a_gap_with_no_sound_to_go_by_stays_silent(self):
        gap = (1000, 3000)
        n = 4000
        np.zeros((n, 6), dtype="<f4").tofile(self.pcm)
        got, _s, _b = run_fill.run(self.spec([gap]), no_voice)
        self.assertEqual((got[0]["filled"], got[0]["why"]), (False, "no sound either side of it to go by"))
        self.assertFalse(self.after().any())
        self.assertEqual(os.path.getsize(self.fills), 0)

    def test_two_plans_for_one_silence_are_filled_once(self):
        gap = (5 * SR, 6 * SR)
        self.film(11, [gap])
        got, _s, _b = run_fill.run(self.spec([gap, (5 * SR + 100, 6 * SR - 100)]), no_voice)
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
        got, _s, _b = run_fill.run(self.spec([word], muted=[scene]), no_voice)
        self.assertEqual((got[0]["filled"], got[0]["why"]), (False, "under a muted scene"))
        self.assertTrue(np.array_equal(self.after(), before))

    def test_a_file_that_is_not_whole_frames_is_refused(self):
        np.zeros(6 * 100 + 1, dtype="<f4").tofile(self.pcm)
        with self.assertRaises(ValueError):
            run_fill.run(self.spec([(10, 50)]), no_voice)


def tone_model(x, rate, pairs):
    """A model that takes a 700 Hz tone in the centre for a voice, wherever it meets one."""
    voice = np.zeros_like(x)
    t = np.arange(x.shape[1])
    c, s = np.cos(2 * np.pi * 700 * t / rate), np.sin(2 * np.pi * 700 * t / rate)
    for a in range(0, x.shape[1], rate // 10):
        w = slice(a, a + rate // 10)
        n = len(t[w])
        voice[2, w] = 2.0 / n * ((x[2, w] * c[w]).sum() * c[w] + (x[2, w] * s[w]).sum() * s[w])
    return x - voice, voice


def hears_nobody(mono, rate):
    return np.zeros((max(1, int(len(mono) / rate) - 1), 527))


class SentenceTests(Job):
    """The real words round a muted one, lifted off the background (docs/NEW-AUDIO.md: a later
    step that redraws a mouth listens to the whole sentence, voice only)."""

    def lifted(self, gaps, spans, seconds=30):
        self.room = room(seconds * SR)
        film = self.room.copy()
        film[:, 2] += 0.2 * np.sin(2 * np.pi * 700 * np.arange(len(film)) / SR)
        for a, b in gaps:
            film[a:b] = 0.0
        film.astype("<f4").tofile(self.pcm)
        path, calls = os.path.join(self.tmp, "sentences.f32"), []

        def split(x, rate, pairs):
            calls.append(x.shape[1])
            return tone_model(x, rate, pairs)
        run_fill.run(dict(self.spec(gaps), sentences={"path": path, "spans": [list(s) for s in spans]}), split)
        return np.fromfile(path, dtype="<f4"), calls

    def tone(self, y):
        return 2.0 / len(y) * abs((y * np.exp(-2j * np.pi * 700 * np.arange(len(y)) / SR)).sum())

    def test_a_sentence_is_the_films_voice_alone_and_silent_where_the_word_was(self):
        gap, said = (12 * SR, 12 * SR + SR // 2), (10 * SR, 14 * SR)
        y, calls = self.lifted([gap], [said])
        self.assertEqual((len(y), len(calls)), (4 * SR, 1))              # the fill's own separation
        a, b = gap[0] - said[0], gap[1] - said[0]
        self.assertFalse(y[a:b].any())
        self.assertAlmostEqual(self.tone(y[:a]), 0.2, delta=0.004)
        rest = y[:a] - 0.2 * np.sin(2 * np.pi * 700 * np.arange(said[0], gap[0]) / SR)
        self.assertLess(np.sqrt((rest ** 2).mean()), 0.3 * np.sqrt((self.room[said[0]:gap[0], 2] ** 2).mean()))

    def test_one_that_reaches_further_than_the_fill_looks_is_lifted_on_its_own(self):
        gap = (12 * SR, 12 * SR + SR // 2)
        y, calls = self.lifted([gap], [(3 * SR, 14 * SR), (11 * SR, 13 * SR)])
        self.assertEqual((len(y), len(calls)), (13 * SR, 2))
        self.assertAlmostEqual(self.tone(y[:9 * SR]), 0.2, delta=0.004)
        self.assertFalse(y[9 * SR:9 * SR + SR // 2].any())
        self.assertAlmostEqual(self.tone(y[11 * SR:12 * SR]), 0.2, delta=0.004)   # the second, after the first

    def test_a_film_with_no_centre_speaker_has_its_voice_from_both_sides(self):
        self.assertEqual(fillcore.speaking(["FL", "FR", "FC"]), {2: 1.0})
        self.assertEqual(fillcore.speaking(["FL", "FR"]), {0: 0.7071, 1: 0.7071})
        self.assertEqual(fillcore.speaking(["FC"]), {0: 1.0})

    def test_what_fails_costs_the_fill_nothing(self):
        gap = (5 * SR, 6 * SR)
        self.film(11, [gap])
        spec = dict(self.spec([gap]), sentences={"path": os.path.join(self.tmp, "no", "where"), "spans": [[4 * SR, 7 * SR]]})
        got, _s, _b = run_fill.run(spec, no_voice)
        self.assertTrue(got[0]["filled"])
        # And a voice that cannot be written: the gap is filled, and no half file is left.
        self.film(11, [gap])
        spec["sentences"]["path"] = path = os.path.join(self.tmp, "s.f32")
        real, run_fill.fillcore.speaking = run_fill.fillcore.speaking, lambda names: {99: 1.0}
        self.addCleanup(setattr, run_fill.fillcore, "speaking", real)
        got, _s, _b = run_fill.run(spec, no_voice)
        self.assertTrue(got[0]["filled"])
        self.assertFalse(os.path.exists(path) or os.path.exists(path + ".part"))


class Stopped(Exception):
    pass


class CarryOnTests(Job):
    """Activated again, a film goes on inside the step it was stopped in. A stop is the process gone, at any moment."""

    WORDS = [(5 * SR, 6 * SR), (30 * SR, 31 * SR), (55 * SR, 56 * SR)]
    SAID = [(4 * SR, 7 * SR), (20 * SR, 40 * SR), (54 * SR, 57 * SR)]

    def job(self, seed=0):
        self.film(70, self.WORDS, seed=seed)
        return dict(self.spec(self.WORDS), cover=True, kept={"dir": os.path.join(self.tmp, "kept"), "by": "m/r5"},
                    sentences={"path": os.path.join(self.tmp, "s.f32"), "spans": [list(s) for s in self.SAID]})

    def model(self, stop_at=None):
        """(the model, the list of what it was asked for)"""
        asked = []

        def split(x, rate, pairs):
            if len(asked) == stop_at:
                raise Stopped()
            asked.append(x.shape[1])
            return x * 0.75, x * 0.25
        return split, asked

    def made(self):
        with open(self.fills, "rb") as f, open(os.path.join(self.tmp, "s.f32"), "rb") as g:
            return self.after().tobytes(), f.read(), g.read()

    def test_a_stopped_fill_goes_on_where_it_was_and_the_sound_is_the_same(self):
        split, asked = self.model()
        want = run_fill.run(dict(self.job(), kept=None), split)
        whole, all_of_it = self.made(), len(asked)
        self.assertEqual(all_of_it, 4)                                      # three words, one long sentence
        for stop in range(all_of_it):
            shutil.rmtree(os.path.join(self.tmp, "kept"), True)
            split, asked = self.model(stop)
            with self.assertRaises(Stopped):
                run_fill.run(self.job(), split)
            split, asked = self.model()
            got = run_fill.run(self.job(), split)
            self.assertEqual(len(asked), all_of_it - stop)
            self.assertEqual(self.made(), whole)
            self.assertEqual(json.dumps(got), json.dumps(want))

    def test_other_sound_or_another_mute_is_made_afresh(self):
        split, asked = self.model()
        run_fill.run(self.job(), split)
        for sound, over, again in ((1, {}, 4), (0, {"seed": 9}, 4), (0, {}, 0),
                                   (0, {"kept": {"dir": os.path.join(self.tmp, "kept"), "by": "m/r6"}}, 4)):
            split, asked = self.model()
            run_fill.run(dict(self.job(seed=sound), **over), split)
            self.assertEqual(len(asked), again, (sound, over))

    def test_all_that_a_scene_goes_by_is_in_the_name_it_is_kept_by(self):
        made, sound = [], room(2000)
        real = run_fill.scene_part
        self.addCleanup(setattr, run_fill, "scene_part", real)
        run_fill.scene_part = lambda x, here, *_a: made.append(1) or (x * 0.5, [(700, 800)], {"events": []})
        store = run_fill.kept.Kept({"dir": os.path.join(self.tmp, "kept"), "by": "m"})
        usual = {"sound": sound, "here": (500, 1500), "w_lo": 90, "kind": "violent", "replaced": [(600, 650)],
                 "names": NAMES, "rate": SR, "seed": 0, "split": None, "listen": None, "parts": None, "sounds": {}}
        first = run_fill.kept_scene_part(store, **usual)
        again = run_fill.kept_scene_part(store, **usual)
        self.assertEqual((len(made), first[1:]), (1, again[1:]))
        self.assertTrue(np.array_equal(first[0][:, 500:1500].astype("<f4"), again[0][:, 500:1500].astype("<f4")))
        for n, other in enumerate(({"kind": "sex"}, {"replaced": []}, {"sounds": None}, {"here": (500, 1400)},
                                   {"w_lo": 91}, {"seed": 1}, {"sound": sound * 0.9}, {"gun": True}, {"instead": []},
                                   {"instead": [(1, 2, "door")]}, {"parts": run_fill.softscene.whole})):
            run_fill.kept_scene_part(store, **dict(usual, **other))
            self.assertEqual(len(made), n + 2, other)

    def test_a_fill_that_is_no_sound_is_not_kept(self):
        """The network can give back nothing but NaN, once. Kept, it would be found again for good."""
        split, asked = self.model()
        want = run_fill.run(dict(self.job(), kept=None), split)
        whole = self.made()

        def once_bad(x, rate, pairs):
            room_, voice = split(x, rate, pairs)
            return (room_ * np.nan if len(asked) == 1 else room_), voice
        del asked[:]
        bad = run_fill.run(self.job(), once_bad)
        self.assertNotEqual(json.dumps(bad), json.dumps(want))
        del asked[:]
        got = run_fill.run(self.job(), split)
        self.assertEqual(len(asked), 1)
        self.assertEqual((json.dumps(got), self.made()), (json.dumps(want), whole))

    def test_another_sentence_round_a_kept_word_is_lifted(self):
        split, _asked = self.model()
        run_fill.run(self.job(), split)
        job = self.job()
        job["sentences"]["spans"][0] = [int(4.5 * SR), int(7.5 * SR)]          # as long as before: moved
        split, asked = self.model()
        run_fill.run(job, split)
        self.assertEqual(len(asked), 1)
        self.assertEqual(os.path.getsize(os.path.join(self.tmp, "s.f32")), 4 * 26 * SR)


class SceneTests(Job):
    """A scene whose sound is made again, on a film 30 s long with the scene from 8 to 20 s."""

    SCENE = (8 * SR, 20 * SR)

    def film_with_a_scene(self, words=(), level_db=-45.0):
        self.room = room(30 * SR, level_db)
        said = np.zeros_like(self.room)
        said[:, 2] = 0.2 * np.sin(2 * np.pi * 700 * np.arange(30 * SR) / SR)
        film = self.room + said
        for a, b in words:
            film[a:b] = 0.0
        lo, hi = self.SCENE
        self.range = (lo - 3 * SR, hi + 3 * SR)
        film[self.range[0]:self.range[1]].astype("<f4").tofile(self.pcm + ".scenes")
        gated = film.copy()
        gated[lo:hi] = 0.0
        gated.astype("<f4").tofile(self.pcm)
        return gated

    def spec_with(self, gaps=(), **over):
        lo, hi = self.SCENE
        return dict(self.spec(gaps), scenes=dict({
            "pcm": self.pcm + ".scenes", "ranges": [list(self.range)],
            "spans": [{"lo": lo, "hi": hi, "kind": "sex"}], "listener": "unused"}, **over))

    def tone(self, x, a, b):
        t = np.arange(b - a)
        return 2.0 / (b - a) * abs((x[a:b, 2] * np.exp(-2j * np.pi * 700 * t / SR)).sum())

    def test_the_room_comes_back_and_the_voice_does_not(self):
        before = self.film_with_a_scene()
        seen = []
        gaps, scenes, beds = run_fill.run(self.spec_with(), tone_model,
                                          lambda n, t: seen.append((n, t)), hears_nobody)
        after = self.after()
        lo, hi = self.SCENE
        self.assertTrue(np.array_equal(after[:lo], before[:lo]))
        self.assertTrue(np.array_equal(after[hi:], before[hi:]))
        mid = slice(lo + SR, hi - SR)
        self.assertGreater(np.corrcoef(after[mid, 0], self.room[mid, 0])[0, 1], 0.98)
        self.assertLess(self.tone(after, lo + SR, hi - SR), 0.001)
        self.assertEqual((gaps, scenes[0]["why"], len(beds)), ([], "", 2))
        self.assertEqual(seen[-1], (1, 1))
        kept = np.fromfile(self.fills, dtype="<f4").reshape(-1, len(NAMES))
        for b in beds:
            n = b["at"][1] - b["at"][0]
            self.assertTrue(np.array_equal(kept[b["offset"]:b["offset"] + n],
                                           after[b["at"][0]:b["at"][1]]))

    def test_a_word_muted_inside_it_is_filled_from_the_new_sound(self):
        word = (12 * SR, 12 * SR + SR // 2)
        self.film_with_a_scene(words=[word])
        gaps, _scenes, beds = run_fill.run(self.spec_with([word]), tone_model, None, hears_nobody)
        self.assertEqual((gaps[0]["filled"], gaps[0]["at"]), (True, list(word)))
        self.assertFalse(any(b["at"][0] < word[1] and word[0] < b["at"][1] for b in beds))
        after = self.after()
        self.assertTrue(after[word[0] + 2000:word[1] - 2000].any(axis=1).all())
        self.assertLess(self.tone(after, *word), 0.002)
        kept = np.fromfile(self.fills, dtype="<f4").reshape(-1, len(NAMES))
        n = gaps[0]["offset"]
        self.assertTrue(np.array_equal(kept[n:n + word[1] - word[0]], after[word[0]:word[1]]))

    def test_a_scene_that_was_made_is_not_made_again_after_a_stop(self):
        def asks(stop=None):
            calls = []

            def split(x, rate, pairs):
                if len(calls) == stop:
                    raise Stopped()                             # the word, after the scene
                calls.append(x.shape[1])
                return tone_model(x, rate, pairs)
            return split, calls
        word = (25 * SR, 26 * SR)
        keep = {"dir": os.path.join(self.tmp, "kept"), "by": "m"}
        self.film_with_a_scene(words=[word])
        split, all_of_it = asks()
        want = run_fill.run(self.spec_with([word]), split, None, hears_nobody)
        whole = self.after()
        self.film_with_a_scene(words=[word])
        split, _calls = asks(stop=len(all_of_it) - 1)
        with self.assertRaises(Stopped):
            run_fill.run(dict(self.spec_with([word]), kept=keep), split, None, hears_nobody)
        self.film_with_a_scene(words=[word])
        split, calls = asks()
        got = run_fill.run(dict(self.spec_with([word]), kept=keep), split, None, hears_nobody)
        self.assertEqual(len(calls), 1)                         # the word alone
        self.assertEqual(json.dumps(got), json.dumps(want))
        self.assertTrue(np.array_equal(self.after(), whole))

    def test_a_scene_that_cannot_be_made_stays_silent_and_so_does_a_word_in_it(self):
        word = (12 * SR, 12 * SR + SR // 2)
        before = self.film_with_a_scene(words=[word])

        def broken(x, rate, pairs):
            raise RuntimeError("no memory")
        gaps, scenes, beds = run_fill.run(self.spec_with([word]), broken, None, hears_nobody)
        self.assertEqual((scenes[0]["why"], beds), ("no memory", []))
        self.assertEqual((gaps[0]["filled"], gaps[0]["why"]), (False, "under a muted scene"))
        self.assertTrue(np.array_equal(self.after(), before))

    def test_a_scene_whose_sound_is_not_off_is_not_touched(self):
        before = self.film_with_a_scene()
        before[14 * SR:15 * SR] = 0.1
        before.astype("<f4").tofile(self.pcm)
        _g, scenes, beds = run_fill.run(self.spec_with(), tone_model, None, hears_nobody)
        self.assertEqual(beds, [])
        self.assertIn("not off", scenes[0]["why"])
        self.assertTrue(np.array_equal(self.after(), before))

    def test_a_scene_whose_own_sound_was_not_kept_is_not_made(self):
        self.film_with_a_scene()
        _g, scenes, beds = run_fill.run(self.spec_with(ranges=[[0, 5 * SR]]), tone_model, None,
                                        hears_nobody)
        self.assertEqual((beds, scenes[0]["why"]), ([], "the scene's own sound was not kept"))

    def test_a_phone_that_went_with_somebodys_window_rings_again_and_is_in_the_record(self):
        """The plot comes right after the censorship. And everything said of it is in the film's own samples."""
        import test_plotsounds as tp
        self.film_with_a_scene()
        film = np.fromfile(self.pcm + ".scenes", dtype="<f4").reshape(-1, len(NAMES))
        ring = np.zeros((len(NAMES), len(film)))
        at = 14 * SR
        tp.ring(ring, tp.RING, (at - self.range[0]) / SR, level=0.05)
        tp.ring(ring, tp.MOAN, (at - self.range[0]) / SR - 0.2, 1.4, level=0.05)
        (film + ring.T).astype("<f4").tofile(self.pcm + ".scenes")
        _g, scenes, _beds = run_fill.run(self.spec_with(), tone_model, None, tp.hear, sounds=tp.library())
        self.assertEqual(scenes[0]["why"], "")
        told = scenes[0]["info"][0]["events"]
        self.assertEqual([(e["name"], e["now"]) for e in told], [("phone", "made")])
        self.assertAlmostEqual(told[0]["at"] / SR, 14.0, delta=0.05)
        after = self.after().T
        self.assertGreater(tp.strength(after[2], tp.RING, at, at + SR // 3), 0.005)
        self.assertLess(tp.strength(after[2], tp.MOAN, at, at + SR // 3), 0.001)

    def test_the_films_own_ring_comes_back_without_the_voice_over_it(self):
        """What is brought back is the film less its voices, never the film: a line that was taken
        out must not ride back in on a phone."""
        import test_plotsounds as tp
        self.film_with_a_scene()
        film = np.fromfile(self.pcm + ".scenes", dtype="<f4").reshape(-1, len(NAMES))
        more, at = np.zeros((len(NAMES), len(film))), 13 * SR + SR // 2
        tp.ring(more, tp.RING, (at - self.range[0]) / SR, 0.4, level=0.05)
        tp.ring(more, tp.MOAN, (12 * SR - self.range[0]) / SR, 0.25, level=0.05)     # its window goes
        (film + more.T).astype("<f4").tofile(self.pcm + ".scenes")
        _g, scenes, _beds = run_fill.run(self.spec_with(), tone_model, None, tp.hear, sounds=tp.library())
        self.assertEqual([(e["name"], e["now"]) for e in scenes[0]["info"][0]["events"]], [("phone", "own")])
        self.assertGreater(scenes[0]["info"][0]["replaced"], 1.0)
        after = self.after()
        self.assertGreater(tp.strength(after[:, 2], tp.RING, at, at + SR // 3), 0.03)
        self.assertLess(self.tone(after, at, at + SR // 3), 0.002)

    def test_a_shot_in_a_scene_filtered_for_both_is_softer_and_in_one_for_sex_alone_not_asked(self):
        import test_plotsounds as tp
        for kind, want in (("sex+violent", [("shot", "softer")]), ("sex", [])):
            self.film_with_a_scene()
            film = np.fromfile(self.pcm + ".scenes", dtype="<f4").reshape(-1, len(NAMES))
            bang, at = np.zeros((len(NAMES), len(film))), 14 * SR
            tp.ring(bang, tp.SHOT, (at - self.range[0]) / SR, 0.5, level=0.05)
            (film + bang.T).astype("<f4").tofile(self.pcm + ".scenes")
            lo, hi = self.SCENE
            spec = self.spec_with(spans=[{"lo": lo, "hi": hi, "kind": kind}])
            _g, scenes, _beds = run_fill.run(spec, tone_model, None, tp.hear, sounds=tp.library())
            self.assertEqual([(e["name"], e["now"]) for e in scenes[0]["info"][0]["events"]], want, kind)

    def test_where_nobody_talks_in_a_line_that_is_said_again_the_sound_is_still_the_new_one(self):
        """The voice model hears nobody in its first two seconds, so they are the film's to the
        sample: given back, the new line could not be said there."""
        self.film_with_a_scene()
        a = self.SCENE[0] - self.range[0]

        def starts_late(x, rate, pairs):
            bed, voice = tone_model(x, rate, pairs)
            if x.shape[1] > 3 * SR:
                voice[:, a:a + 2 * SR] = 0.0
            return x - voice, voice
        spec = self.spec_with(spans=[{"lo": self.SCENE[0], "hi": self.SCENE[1], "kind": "line", "on": True}])
        _g, scenes, beds = run_fill.run(spec, starts_late, None, hears_nobody)
        self.assertEqual((scenes[0]["why"], scenes[0]["back"]), ("", []))
        self.assertEqual((beds[0]["at"][0], beds[-1]["at"][1]), self.SCENE)

    def test_a_line_that_is_said_again_leaves_its_stretch_of_a_scene_that_plays(self):
        word = (12 * SR, 12 * SR + SR // 2)
        self.film_with_a_scene(words=[word])
        spec = self.spec_with([word], spans=[{"lo": self.SCENE[0], "hi": self.SCENE[1], "kind": "line", "on": True}])
        gaps, scenes, beds = run_fill.run(spec, tone_model, None, hears_nobody)
        self.assertEqual((scenes[0]["why"], scenes[0]["back"], gaps[0]["filled"]), ("", [], True))
        after, (lo, hi) = self.after(), self.SCENE
        self.assertLess(self.tone(after, lo + SR, hi - SR), 0.001)
        # Every sample of it is said to be new, so that the line may be spoken over all of it.
        self.assertEqual((beds[0]["at"][0], beds[-1]["at"][1]), (lo, hi))
        self.assertEqual(sum(b["at"][1] - b["at"][0] for b in beds), hi - lo - (word[1] - word[0]))

        def talks(mono, rate):
            m = np.zeros((max(1, int(len(mono) / rate) - 1), 527))
            m[:, 0] = 0.9
            return m
        self.film_with_a_scene(words=[word])
        gaps, scenes, beds = run_fill.run(spec, tone_model, None, talks)
        self.assertIn("still heard", scenes[0]["why"])
        self.assertEqual(scenes[0]["back"], [list(self.SCENE)])        # the film says its own line
        self.assertTrue(gaps[0]["filled"])                             # and the mute has its background

    def test_the_parts_of_a_long_scene(self):
        self.assertEqual(run_fill.scene_parts(0, 180 * 10, 10), [(0, 1800)])
        self.assertEqual(run_fill.scene_parts(5, 5 + 1801, 10), [(5, 905), (905, 1806)])

    def test_what_must_stay_silent(self):
        self.assertEqual(run_fill.still_silent([(0, 100)], [(0, 30), (60, 100)], [(30, 40), (45, 55)], 2),
                         [(42, 60)])


class ViolentSceneTests(Job):
    """A very violent scene from 8 to 20 s, a shot at 12, whose sound is on today (`on`)."""

    SCENE = (8 * SR, 20 * SR)

    def film_with_a_shot(self, words=()):
        import test_softscene
        n = 30 * SR
        self.calm = room(n, -52.0)
        shot = np.zeros((n, len(NAMES)))
        k = SR // 2
        shot[12 * SR:12 * SR + k, 2] = 0.2 * np.sin(2 * np.pi * 5000 * np.arange(k) / SR) \
            * np.exp(-np.arange(k) / (0.1 * SR))
        film = self.calm + shot
        for a, b in words:
            film[a:b] = 0.0
        lo, hi = self.SCENE
        self.range = (lo - 3 * SR, hi + 3 * SR)
        self.film_ = film.astype("<f4")
        self.film_[self.range[0]:self.range[1]].tofile(self.pcm + ".scenes")
        gated = self.film_.copy()
        gated[lo:hi] = 0.0
        gated.tofile(self.pcm)
        self.hear, self.sounds = test_softscene.hear, test_softscene.soft_sounds()
        return gated

    def job(self, gaps=(), **over):
        lo, hi = self.SCENE
        span = dict({"lo": lo, "hi": hi, "kind": "violent", "on": True}, **over)
        return dict(self.spec(gaps), scenes={"pcm": self.pcm + ".scenes", "ranges": [list(self.range)],
                                             "spans": [span], "listener": "unused"})

    @staticmethod
    def parts(x, rate, full):
        """Everything is effects, as the splitter has it when nobody talks and nothing plays."""
        effects = np.array(x)
        effects[[i for i in range(len(x)) if i not in full]] = 0.0
        return {"speech": np.zeros_like(x), "music": np.zeros_like(x), "effects": effects}

    def strength(self, x, a, b):
        t = np.arange(b - a)
        return 2.0 / (b - a) * abs((x[a:b, 2] * np.exp(-2j * np.pi * 5000 * t / SR)).sum())

    def run_it(self, spec, parts=None, listen=None):
        return run_fill.run(spec, no_voice, None, listen or self.hear, parts=parts or self.parts,
                            sounds=self.sounds)

    def test_the_shot_goes_and_every_other_sample_is_the_films(self):
        self.film_with_a_shot()
        _g, scenes, beds = self.run_it(self.job())
        after = self.after()
        self.assertEqual((scenes[0]["why"], scenes[0]["info"][0]["hits"]), ("", 1))
        told, = scenes[0]["info"][0]["events"]
        self.assertEqual((told["name"], told["now"]), ("shot", "softer"))
        self.assertAlmostEqual(told["at"] / SR, 12.0, delta=0.03)
        self.assertGreater(self.strength(self.film_, 12 * SR, 12 * SR + SR // 4), 0.05)
        self.assertLess(self.strength(after, 12 * SR, 12 * SR + SR // 4), 0.001)
        self.assertTrue(np.array_equal(after[:11 * SR], self.film_[:11 * SR]))
        self.assertTrue(np.array_equal(after[14 * SR:], self.film_[14 * SR:]))
        # New sound is what is not the film's: the rest is given back, and all of it is said.
        self.assertEqual(len(beds), 1)
        (a, b), back = beds[0]["at"], scenes[0]["back"]
        self.assertTrue(11.5 * SR < a <= 12 * SR and 12.3 * SR < b < 14 * SR, (a, b))
        self.assertEqual(back, [[self.SCENE[0], a], [b, self.SCENE[1]]])
        self.assertFalse(np.array_equal(after[a:a + 10], self.film_[a:a + 10]))
        kept = np.fromfile(self.fills, dtype="<f4").reshape(-1, len(NAMES))
        self.assertTrue(np.array_equal(kept[:b - a], after[a:b]))

    def test_the_gun_the_engine_tells_of_reaches_the_scene(self):
        self.film_with_a_shot()
        half = lambda mono, rate: self.hear(mono, rate) * np.where(np.arange(527) == 0, 1.0, 0.45)
        names = lambda **over: [e["name"] for e in self.run_it(self.job(**over), listen=half)[1][0]["info"][0]["events"]]
        self.assertEqual(names(gun=True), ["shot"])
        self.film_with_a_shot()
        self.assertEqual(names(), ["thud"])

    def test_what_stands_for_a_shot_reaches_the_scene(self):
        self.film_with_a_shot()
        self.sounds.by_kind["door"] = self.sounds.by_kind["thud"]
        _g, scenes, _b = self.run_it(self.job(instead=[[0, 11 * SR, "thud"], [11 * SR, 14 * SR, "door"]]))
        told, = scenes[0]["info"][0]["events"]
        self.assertEqual((told["name"], told["now"], told["as"], scenes[0]["no_shots"]), ("shot", "other", "door", True))
        self.film_with_a_shot()
        self.assertNotIn("no_shots", self.run_it(self.job())[1][0])

    def broken(self, *_a):
        raise RuntimeError("out of memory")

    def test_where_the_scene_cannot_be_made_the_shot_goes_all_the_same(self):
        """Where a soft one is allowed, it plays as it did. Where none is, the room goes on without it."""
        at = 12 * SR, 12 * SR + SR // 4
        self.film_with_a_shot()
        _g, scenes, _b = self.run_it(self.job(), parts=self.broken)
        self.assertEqual((scenes[0]["why"], scenes[0]["back"]), ("out of memory", [list(self.SCENE)]))
        self.assertGreater(self.strength(self.after(), *at), 0.05)
        for parts in (self.broken, False):
            self.film_with_a_shot()
            _g, scenes, _b = run_fill.run(self.job(instead=[]), no_voice, None, self.hear, parts=parts or None, sounds=self.sounds)
            after = self.after()
            self.assertEqual((scenes[0]["why"], [e["now"] for e in scenes[0]["info"][0]["events"]]), ("", ["other"]))
            self.assertIn("splitter" if not parts else "memory", scenes[0]["info"][0]["plain"])
            self.assertLess(self.strength(after, *at), 0.001)
            self.assertTrue(np.array_equal(after[14 * SR:], self.film_[14 * SR:]))
            self.assertTrue(after[at[0]:at[1]].any(axis=1).all())

    def test_with_nobody_to_listen_a_scene_a_shot_is_told_of_is_silent(self):
        for gun in (True, False):
            self.film_with_a_shot()
            _g, scenes, _b = self.run_it(self.job(instead=[], gun=gun), listen=self.broken)
            self.assertEqual(scenes[0]["why"], "out of memory")
            self.assertEqual((scenes[0]["holes"], scenes[0]["back"]), ([list(self.SCENE)], []) if gun else ([], [list(self.SCENE)]))
            self.assertEqual(self.after()[self.SCENE[0]:self.SCENE[1]].any(), not gun)

    def test_a_muted_scene_is_all_new_sound(self):
        """Its calm stretches are the film's own too, and the gate holds a muted scene to
        silence wherever no new sound is recorded: so all of it is recorded."""
        self.film_with_a_shot()
        _g, scenes, beds = self.run_it(self.job(on=False))
        self.assertEqual((beds[0]["at"][0], beds[-1]["at"][1]), self.SCENE)
        self.assertEqual(scenes[0]["back"], [])
        self.assertTrue(np.array_equal(self.after()[14 * SR:], self.film_[14 * SR:]))

    def test_a_phone_that_went_with_a_stretch_no_blow_explains_rings_again(self):
        """A violent sound that never jumps out of the room takes all of the effects there with it."""
        import test_plotsounds as tp
        self.film_with_a_shot()
        film = np.fromfile(self.pcm + ".scenes", dtype="<f4").reshape(-1, len(NAMES))
        film[:, 2] -= self.film_[self.range[0]:self.range[1], 2] - self.calm[self.range[0]:self.range[1], 2]
        more, at = np.zeros((len(NAMES), len(film))), 15 * SR + SR // 2
        n = 5 * SR
        a = 13 * SR - self.range[0]
        more[2, a:a + n] = 0.01 * np.sin(np.pi * np.arange(n) / n) * np.sin(2 * np.pi * 5000 * np.arange(n) / SR)
        tp.ring(more, tp.RING, (at - self.range[0]) / SR, 0.5, level=0.03)
        (film + more.T).astype("<f4").tofile(self.pcm + ".scenes")
        self.sounds.by_kind = dict(tp.library().by_kind, **self.sounds.by_kind)
        both = lambda mono, rate: np.maximum(self.hear(mono, rate), tp.hear(mono, rate))
        _g, scenes, _beds = self.run_it(self.job(), listen=both)
        info = scenes[0]["info"][0]
        self.assertEqual((scenes[0]["why"], info["hits"]), ("", 0), info)
        self.assertGreater(info["bare"] + info["unsafe"], 0)
        rings = [e for e in info["events"] if e["name"] == "phone"]
        self.assertEqual([e["now"] for e in rings], ["made"], info)
        self.assertGreater(tp.strength(self.after()[:, 2], tp.RING, at, at + SR // 4), 0.003)

    def test_a_blow_that_sounds_like_a_door_does_not_come_back_as_one(self):
        """MEASURED in Drive's lift: a man thrown at the wall is a knock and a door to the listener."""
        import test_plotsounds as tp
        self.film_with_a_shot()
        film = np.fromfile(self.pcm + ".scenes", dtype="<f4").reshape(-1, len(NAMES))
        more, n, a = np.zeros((len(NAMES), len(film))), 4 * SR, 15 * SR - self.range[0]
        more[2, a:a + n] = 0.01 * np.sin(np.pi * np.arange(n) / n) * np.sin(2 * np.pi * 5000 * np.arange(n) / SR)
        tp.ring(more, tp.KNOCK, 12.0 - self.range[0] / SR, 0.3, level=0.03)
        (film + more.T).astype("<f4").tofile(self.pcm + ".scenes")
        self.sounds.by_kind = dict(tp.library().by_kind, **self.sounds.by_kind)
        both = lambda mono, rate: np.maximum(self.hear(mono, rate), tp.hear(mono, rate))
        _g, scenes, _beds = self.run_it(self.job(), listen=both)
        info = scenes[0]["info"][0]
        self.assertEqual((scenes[0]["why"], info["hits"]), ("", 1), info)
        self.assertGreater(info["bare"] + info["unsafe"], 0)
        self.assertEqual([e["name"] for e in info["events"] if e["name"] == "knock"], [])
        self.assertLess(tp.strength(self.after()[:, 2], tp.KNOCK, 12 * SR, 12 * SR + SR // 4), 0.002)
        self.assertNotIn("out", info)

    def test_what_no_step_can_make_safe_is_named(self):
        """A listener that will not be satisfied: that window is a hole, and is said to be."""
        self.film_with_a_shot()

        def never(mono, rate):
            m = np.array(self.hear(mono, rate))
            m[4:6, 427] = 0.9                                  # a gunshot at 12 to 15 s, whatever
            return m
        _g, scenes, _beds = self.run_it(self.job(), listen=never)
        (a, b), = scenes[0]["holes"]
        self.assertFalse(self.after()[a:b].any())
        self.assertTrue(a < 13 * SR < b)

    def test_a_scene_that_cannot_be_made_has_the_sound_it_has_today(self):
        """Played, it plays; muted, it stays muted (the hub's rule: every new sound feature
        falls back alone, to what that scene has today)."""
        def broken(x, rate, full):
            raise RuntimeError("no memory")
        gated = self.film_with_a_shot()
        _g, scenes, beds = self.run_it(self.job(), parts=broken)
        self.assertEqual((scenes[0]["why"], scenes[0]["back"], beds), ("no memory", [list(self.SCENE)], []))
        self.assertTrue(np.array_equal(self.after(), self.film_))
        gated = self.film_with_a_shot()
        _g, scenes, beds = self.run_it(self.job(on=False), parts=broken)
        self.assertEqual((scenes[0]["why"], scenes[0]["back"], beds), ("no memory", [], []))
        self.assertTrue(np.array_equal(self.after(), gated))

    def test_a_scene_half_made_keeps_its_first_half(self):
        self.film_with_a_shot()
        calls = []

        def second_fails(x, rate, full):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("no memory")
            return self.parts(x, rate, full)
        was = run_fill.LONGEST_VIOLENT_S
        self.addCleanup(setattr, run_fill, "LONGEST_VIOLENT_S", was)
        run_fill.LONGEST_VIOLENT_S = 6.0
        _g, scenes, beds = self.run_it(self.job(), parts=second_fails)
        self.assertEqual(scenes[0]["back"][-1], [14 * SR, 20 * SR])
        self.assertLess(beds[-1]["at"][1], 14 * SR)
        self.assertTrue(np.array_equal(self.after()[14 * SR:], self.film_[14 * SR:]))

    def test_a_line_that_is_said_again_reaches_the_softener(self):
        import softscene
        self.film_with_a_shot()
        seen = []
        was = softscene.make
        self.addCleanup(setattr, softscene, "make", was)
        softscene.make = lambda *a, **k: (seen.append(k["replaced"]), was(*a, **k))[1]
        self.run_it(self.job(replaced=[[9 * SR, 10 * SR]]))
        w = self.range[0]
        self.assertEqual(seen, [[(9 * SR - w, 10 * SR - w)]])

    def test_a_word_muted_in_it_is_filled_made_or_not(self):
        word = (16 * SR, 16 * SR + SR // 2)
        for parts in (None, lambda x, rate, full: 1 / 0):
            self.film_with_a_shot(words=[word])
            gaps, _scenes, _beds = self.run_it(self.job([word]), parts=parts)
            self.assertEqual((gaps[0]["filled"], gaps[0]["at"]), (True, list(word)), gaps[0]["why"])

    def test_with_no_splitter_it_says_so(self):
        self.film_with_a_shot()
        _g, scenes, _b = run_fill.run(self.job(), no_voice, None, self.hear)
        self.assertIn("splitter", scenes[0]["why"])
        self.assertTrue(np.array_equal(self.after(), self.film_))

    def test_with_no_soft_sounds_it_says_that(self):
        self.film_with_a_shot()
        self.sounds = None
        _g, scenes, _b = self.run_it(self.job())
        self.assertEqual(scenes[0]["why"], "the soft sounds could not be loaded")

    def test_a_shot_in_a_sex_scene_goes_with_the_people(self):
        """Where a sex scene and a very violent one overlap, both are taken out."""
        for kind, least, most in (("sex", 0.05, 1.0), ("sex+violent", 0.0, 0.002)):
            self.film_with_a_shot()
            _g, scenes, _b = self.run_it(self.job(kind=kind, on=False))
            self.assertEqual(scenes[0]["why"], "")
            got = self.strength(self.after(), 12 * SR, 12 * SR + SR // 4)
            self.assertTrue(least <= got <= most, (kind, got))


class MainTests(Job):
    def test_no_spec_and_no_model_are_said_not_raised(self):
        out = os.path.join(self.tmp, "out.json")
        self.assertEqual(run_fill.main(["--spec", os.path.join(self.tmp, "nope.json"), "--out", out]), 1)
        spec = os.path.join(self.tmp, "spec.json")
        with open(spec, "w") as f:
            json.dump(dict(self.spec([]), model=os.path.join(self.tmp, "no-model")), f)
        self.assertEqual(run_fill.main(["--spec", spec, "--out", out]), 1)
        self.assertFalse(os.path.exists(out))

    def test_a_listener_that_will_not_load_leaves_every_scene_as_it_is_today(self):
        scene = ViolentSceneTests("run_it")
        scene.setUp()
        self.addCleanup(scene.doCleanups)
        scene.film_with_a_shot()
        spec, out = os.path.join(scene.tmp, "spec.json"), os.path.join(scene.tmp, "out.json")
        job = scene.job()
        job["scenes"].update(listener=os.path.join(scene.tmp, "nobody.onnx"),
                             splitter=scene.tmp, sounds=scene.tmp)
        with open(spec, "w") as f:
            json.dump(job, f)
        import separator

        class NoModel(object):
            def __init__(self, *_a):
                self.device = "cpu"
        was = separator.Separator
        self.addCleanup(setattr, separator, "Separator", was)
        separator.Separator = NoModel
        self.assertEqual(run_fill.main(["--spec", spec, "--out", out, "--device", "cpu"]), 0)
        with open(out) as f:
            doc = json.load(f)
        self.assertEqual((doc["scenes"][0]["back"], doc["beds"]), ([list(scene.SCENE)], []))
        self.assertTrue(doc["scenes"][0]["why"])
        self.assertTrue(np.array_equal(scene.after(), scene.film_))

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
        self.assertEqual((doc["schema"], doc["rate"], doc["channels"]), (run_fill.SCHEMA, SR, NAMES))
        self.assertTrue(doc["gaps"][0]["filled"])
        after = self.after()
        self.assertTrue(np.array_equal(after[:gap[0]], before[:gap[0]]))
        self.assertTrue(after[gap[0] + 2000:gap[1] - 2000].any(axis=1).all())


if __name__ == "__main__":
    unittest.main()
