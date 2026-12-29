"""Room tone for the mutes nothing better can cover: where it is measured, and where it goes."""
import os
import unittest

import numpy as np

import fillcore
import run_fill
import roomtone
from test_run_fill import NAMES, SR, Job, room


def db(x):
    return 10 * np.log10(np.mean(np.asarray(x, dtype=np.float64) ** 2) + 1e-20)


def talk(x, a, b, level=0.2):
    """Somebody speaking in the centre: syllables, with the room heard between them."""
    t = np.arange(b - a)
    x[a:b, 2] += (level * np.sin(2 * np.pi * 300 * t / SR) * (np.sin(2 * np.pi * 2 * t / SR) > 0)).astype("<f4")


class ToneTests(unittest.TestCase):
    def test_it_is_as_loud_as_the_room_and_not_as_loud_as_the_talk(self):
        """With no model to take the voice out: the quietest a pitch gets is the room."""
        x = room(20 * SR, -50.0)
        talk(x, 0, 20 * SR)
        x[10 * SR:12 * SR] = 0.0
        y, _far = roomtone.tone(x, NAMES, 10 * SR, 12 * SR, [(10 * SR, 12 * SR)], SR, 1)
        self.assertEqual(y.shape, (2 * SR, 6))
        self.assertAlmostEqual(db(y[SR // 2:-SR // 2, 0]), -51.5, delta=2.0)
        self.assertLess(db(y[SR // 2:-SR // 2, 2]), -40.0)          # the talk is at about -20

    def test_nothing_of_a_muted_span_is_read(self):
        x, hole = room(20 * SR, -50.0), (10 * SR, 12 * SR)
        other = (int(9.2 * SR), int(9.6 * SR))
        a, _f = roomtone.tone(x, NAMES, hole[0], hole[1], [hole, other], SR, 1)
        x[other[0]:other[1]] = 0.7
        x[hole[0]:hole[1]] = 0.7
        b, _f = roomtone.tone(x, NAMES, hole[0], hole[1], [hole, other], SR, 1)
        self.assertTrue(np.array_equal(a, b))

    def test_it_goes_further_away_until_there_is_sound(self):
        x = room(60 * SR, -50.0)
        muted = [(10 * SR, 30 * SR), (30 * SR + 4000, 50 * SR)]
        y, far = roomtone.tone(x, NAMES, 30 * SR + 9000, 31 * SR, muted, SR, 1)
        self.assertAlmostEqual(db(y[9000:-9000]), -51.5, delta=2.0)
        self.assertGreater(far, 18.0)
        self.assertIsNone(roomtone.tone(x, NAMES, 5 * SR, 6 * SR, [(0, 60 * SR)], SR, 1)[0])

    def test_a_long_one_is_no_roar_beside_loud_music(self):
        x = room(30 * SR, -12.0)
        y, _far = roomtone.tone(x, NAMES, 10 * SR, 20 * SR, [(10 * SR, 20 * SR)], SR, 1)
        self.assertLess(max(db(y[:, c]) for c in range(6)), roomtone.LOUDEST_DB + 1.0)

    def chatter(self, seconds, room_db=-60.0):
        """Somebody who hardly stops: 0.85 s of voice, 0.15 of room, at every pitch."""
        x = room(seconds * SR, room_db)
        t = np.arange(len(x))
        x[:, 2] += (0.1 * np.random.default_rng(9).standard_normal(len(x)) * ((t % SR) < 0.85 * SR)).astype("<f4")
        return x

    def test_the_ground_beside_a_mute_is_the_films_quiet_moments(self):
        """MEASURED 2026-12-29 (Bad Thoughts): the fill of a 71 s mute lay 26 dB under the room."""
        x, hole = self.chatter(30), (12 * SR, 15 * SR)
        x[hole[0]:hole[1]] = 0.0
        before, after = roomtone.beside(x, hole[0], hole[1], [hole], SR)
        for side in (before, after):
            self.assertEqual(side.shape, (6, fillcore.N // 2 + 1))
            for c in (0, 2, 3):
                self.assertAlmostEqual(roomtone.level_db(side[c]), -60.0, delta=2.0)

    def test_the_ground_is_never_measured_in_a_mute_and_is_looked_for_past_one(self):
        x, hole, other = self.chatter(40), (12 * SR, 15 * SR), (int(15.2 * SR), 27 * SR)
        x[other[1]:] *= 10.0                                  # another place, 20 dB louder
        a = roomtone.beside(x, hole[0], hole[1], [hole, other], SR)
        x[hole[0]:hole[1]] = x[other[0]:other[1]] = np.nan
        b = roomtone.beside(x, hole[0], hole[1], [hole, other], SR)
        self.assertTrue(np.array_equal(a, b))
        self.assertAlmostEqual(roomtone.level_db(b[0][0]), -60.0, delta=2.0)
        self.assertAlmostEqual(roomtone.level_db(b[1][0]), -40.0, delta=2.0)

    def test_a_short_one_beside_an_engine_joins_up_with_it(self):
        """Pulp Fiction, 1:22:52: the centre speaker hums at -32 dB, the fill of 2.8 s had -43, and its end was a step the
        listener took for a shot."""
        x = room(30 * SR, -60.0)
        x[:, 2] = room(30 * SR, -32.0, seed=8)[:, 2]
        for seconds, level in ((2, -32.0), (6, roomtone.LOUDEST_DB)):
            hole = (12 * SR, (12 + seconds) * SR)
            for side in roomtone.beside(x, hole[0], hole[1], [hole], SR):
                self.assertAlmostEqual(roomtone.level_db(side[2]), level, delta=2.0)
                self.assertAlmostEqual(roomtone.level_db(side[0]), -60.0, delta=2.0)

    def test_a_voice_that_never_stops_is_no_ground(self):
        x, hole = room(20 * SR, -60.0), (8 * SR, 10 * SR)
        syllables = 0.25 + 0.75 * np.abs(np.sin(2 * np.pi * 3 * np.arange(len(x)) / SR))
        x[:, 2] += (0.1 * np.random.default_rng(9).standard_normal(len(x)) * syllables).astype("<f4")
        for side in roomtone.beside(x, hole[0], hole[1], [hole], SR):
            self.assertLessEqual(roomtone.level_db(side[2]), roomtone.LOUDEST_DB + 0.01)
            self.assertAlmostEqual(roomtone.level_db(side[0]), -60.0, delta=2.0)

    def test_a_second_of_talk_is_too_little_to_find_the_ground_in(self):
        x, hole, other = self.chatter(40), (12 * SR, 15 * SR), (int(15.84 * SR), 27 * SR)
        x[15 * SR:other[0]] *= 0.05                          # talk alone, at -46 dB and so under LOUDEST_DB
        x[other[1]:] = room(len(x) - other[1], -60.0, seed=5)
        x[hole[0]:hole[1]] = x[other[0]:other[1]] = 0.0
        self.assertAlmostEqual(roomtone.level_db(roomtone.beside(x, hole[0], hole[1], [hole, other], SR)[1][2]), -60.0, delta=2.5)

    def test_one_side_speaks_for_both_and_a_film_that_is_all_mute_has_none(self):
        x = self.chatter(20)
        before, after = roomtone.beside(x, 15 * SR, 20 * SR, [(15 * SR, 20 * SR)], SR)
        self.assertTrue(np.array_equal(before, after))
        self.assertIsNone(roomtone.beside(x, 5 * SR, 6 * SR, [(0, 20 * SR)], SR))

    def test_a_film_that_is_silent_there_gives_silence(self):
        x = np.zeros((20 * SR, 6), dtype="<f4")
        y, _far = roomtone.tone(x, NAMES, 10 * SR, 12 * SR, [(10 * SR, 12 * SR)], SR, 1)
        self.assertLess(np.abs(y).max(), 1e-5)


class CoverTests(Job):
    def run_it(self, gaps, muted=(), split=None, **more):
        return run_fill.run(dict(self.spec(gaps, muted), cover=True, **more), split)

    def covered(self, a, b, edge=1500):
        return self.after()[a + edge:b - edge].any(axis=1).all()

    def test_with_no_model_every_word_has_its_room(self):
        gap = (5 * SR, 6 * SR)
        before = self.film(11, [gap])
        got, _s, beds = self.run_it([gap])
        self.assertTrue(got[0]["filled"])
        self.assertEqual((got[0]["at"], got[0]["offset"], beds), (list(gap), 0, []))
        self.assertIn("no separation model", got[0]["cover"])
        self.assertTrue(self.covered(*gap))
        after = self.after()
        self.assertTrue(np.array_equal(after[:gap[0]], before[:gap[0]]))
        self.assertTrue(np.array_equal(after[gap[1]:], before[gap[1]:]))
        kept = np.fromfile(self.fills, dtype="<f4").reshape(-1, 6)
        self.assertTrue(np.array_equal(kept, after[gap[0]:gap[1]]))

    def test_a_scene_that_stays_silent_and_a_word_over_its_edge(self):
        """One silence, covered from end to end, in pieces the gate can judge."""
        word, scene = (5 * SR, 6 * SR), (int(5.5 * SR), 30 * SR)
        self.film(36, [(word[0], scene[1])])
        got, _s, beds = self.run_it([word], [scene])
        self.assertEqual((got[0]["filled"], got[0]["why"]), (False, "under a muted scene"))
        self.assertTrue(self.covered(word[0], scene[1]))
        self.assertEqual((beds[0]["at"][0], beds[-1]["at"][1]), (word[0], scene[1]))
        self.assertTrue(all(a["at"][1] == b["at"][0] for a, b in zip(beds, beds[1:])))
        self.assertGreater(len(beds), 2)
        kept, after = np.fromfile(self.fills, dtype="<f4").reshape(-1, 6), self.after()
        for b in beds:
            self.assertEqual((b["scene"], b["filled"]), (None, True))
            self.assertTrue(b["cover"])
            n = b["at"][1] - b["at"][0]
            self.assertTrue(np.array_equal(kept[b["offset"]:b["offset"] + n], after[b["at"][0]:b["at"][1]]))

    def test_sound_that_is_still_on_in_a_mute_is_not_touched(self):
        gap = (5 * SR, 6 * SR)
        x = self.film(11, [gap])
        x[5 * SR + 20000:5 * SR + 30000] = 0.3
        x.tofile(self.pcm)
        got, _s, beds = self.run_it([gap])
        self.assertTrue(np.array_equal(self.after(), x))            # nor the silence on either side of it
        self.assertEqual((got[0]["filled"], beds), (False, []))     # the gate must hear that mute

    def test_with_no_other_sound_in_the_film_it_stays_silent_and_says_so(self):
        gap = (0, 3000)
        np.zeros((3000, 6), dtype="<f4").tofile(self.pcm)
        got, _s, beds = self.run_it([gap])
        self.assertEqual((got[0]["filled"], beds), (False, []))
        self.assertTrue(got[0]["why"])

    def test_a_fill_that_can_be_made_the_better_way_still_is(self):
        gap = (5 * SR, 6 * SR)
        self.film(11, [gap])
        got, _s, _b = self.run_it([gap], split=lambda x, r, p: (x.copy(), np.zeros_like(x)))
        self.assertTrue(got[0]["filled"])
        self.assertFalse(got[0].get("cover"))

    def test_a_scene_nobody_can_make_and_the_words_in_it(self):
        scene, word = (8 * SR, 20 * SR), (12 * SR, 13 * SR)
        film = self.film(30, [scene])
        film.tofile(self.pcm + ".scenes")
        job = {"pcm": self.pcm + ".scenes", "ranges": [[0, 30 * SR]], "listener": "x",
               "spans": [{"lo": scene[0], "hi": scene[1], "kind": "sex"}]}
        _g, scenes, beds = self.run_it([word], scenes=job)
        self.assertTrue(scenes[0]["why"])
        self.assertTrue(self.covered(*scene))
        # The word's time is judged as a word's, against the film with the word in it; the scene's
        # own rows end where the word begins.
        self.assertEqual([(b["scene"], b["at"]) for b in beds if b["at"][0] < word[1] and word[0] < b["at"][1]],
                         [(None, list(word))])
        self.assertEqual(sorted(set(str(b["scene"]) for b in beds)), ["0", "None"])

    def test_a_row_never_runs_over_the_edge_of_a_scene(self):
        """What the film had there is kept in one file for a scene and in another for the rest."""
        scene, silent = (8 * SR, 14 * SR), (int(13.5 * SR), 20 * SR)
        film = self.film(30, [(scene[0], silent[1])])
        film.tofile(self.pcm + ".scenes")
        job = {"pcm": self.pcm + ".scenes", "ranges": [[5 * SR, 17 * SR]], "listener": "x",
               "spans": [{"lo": scene[0], "hi": silent[0], "kind": "sex"}]}
        _g, _scenes, beds = self.run_it([], [silent], scenes=job)
        self.assertTrue(self.covered(scene[0], silent[1]))
        for b in beds:
            self.assertEqual(b["scene"], 0 if b["at"][1] <= silent[0] else None, b)
            self.assertFalse(b["at"][0] < silent[0] < b["at"][1], b)
        self.assertGreater(min(b["at"][1] - b["at"][0] for b in beds), 960)


    def test_of_a_scene_that_plays_only_its_holes_are_covered(self):
        """The film's own quiet inside it is the film's, and stays."""
        x = room(30 * SR, -50.0)
        x[15 * SR:16 * SR] = 0.0                       # the film itself, silent for a second
        x[12 * SR:13 * SR] = 0.0                       # a stretch no step could make safe
        x.tofile(self.pcm)
        scenes = [{"lo": 8 * SR, "hi": 20 * SR, "kind": "violent", "on": True, "why": "",
                   "holes": [[12 * SR, 13 * SR]], "back": []}]
        frames = np.memmap(self.pcm, dtype="<f4", mode="r+").reshape(-1, 6)
        with open(self.fills, "wb") as keep:
            beds = run_fill.cover(frames, self.spec([]), NAMES, SR, [], scenes, [], keep, 0, 960)
        self.assertEqual([b["at"] for b in beds], [[12 * SR, 13 * SR]])
        self.assertFalse(frames[15 * SR:16 * SR].any())


class MainTests(Job):
    def test_no_model_is_no_reason_for_silence(self):
        import json
        gap = (5 * SR, 6 * SR)
        self.film(11, [gap])
        spec, out = os.path.join(self.tmp, "spec.json"), os.path.join(self.tmp, "out.json")
        with open(spec, "w") as f:
            json.dump(dict(self.spec([gap]), cover=True, model=None), f)
        self.assertEqual(run_fill.main(["--spec", spec, "--out", out]), 0)
        with open(out) as f:
            doc = json.load(f)
        self.assertTrue(doc["gaps"][0]["filled"])
        self.assertEqual(doc["device"], "cpu")


del Job

if __name__ == "__main__":
    unittest.main()
