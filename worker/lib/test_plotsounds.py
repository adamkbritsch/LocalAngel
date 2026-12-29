"""The sounds a story needs, back in a scene whose sound was made again; the models stood in for."""
import unittest

import numpy as np

import plotsounds
import scenebed
import softscene
from test_softscene import FULL, NAMES, SR, db, strength

N = 18 * SR
SCENE = (3 * SR, 15 * SR)
RING, KNOCK, MOAN, SHOT = 3100, 2700, 1900, 5000
IDS = {RING: 390, KNOCK: 359, MOAN: 24, SHOT: 427}
SHOT_ID = IDS[SHOT]


def hear(mono, rate, say=0.6):
    """Names what it hears by pitch, in windows of two seconds, one a second."""
    n = max(1, int(len(mono) / float(rate)) - 1)
    m = np.zeros((n, 527))
    for k in range(n):
        for i in range(8):
            a = int((k + i * 0.25) * rate)
            if a + rate // 4 > len(mono):
                break
            for hz, c in IDS.items():
                if strength(mono, hz, a, a + rate // 4) > 0.002:
                    m[k, c] = say
    return m


def room(seed=3):
    x = np.zeros((6, N))
    x[FULL] = np.random.default_rng(seed).standard_normal((5, N)) * 0.0015
    return x


def ring(x, hz, at, seconds=0.8, level=0.03, speaker=2):
    a, k = int(at * SR), int(seconds * SR)
    x[speaker, a:a + k] += level * np.sin(2 * np.pi * hz * np.arange(k) / SR)
    return x


def library(kinds=("phone", "knock", "shot")):
    k = int(0.5 * SR)
    hz = {"phone": RING, "knock": KNOCK, "shot": SHOT}
    out = {}
    for kind in kinds:
        y = np.sin(2 * np.pi * hz[kind] * np.arange(k) / SR)
        out[kind] = [y * np.sqrt(2.0)]
    return softscene.Sounds(out, SR)


def told(new, source, **kw):
    return plotsounds.bring_back(new, source, SR, NAMES, SCENE, kw.pop("holes", []), kw.pop("tag", hear),
                                 kw.pop("sounds", library()), kw.pop("never", scenebed.BODY), **kw)


class BringBackTests(unittest.TestCase):
    """What is heard behind a black screen keeps to the plot, which comes right after the censorship."""

    def test_a_phone_that_went_with_its_window_is_the_films_own_again(self):
        source, new = ring(room(), RING, 8.0), room(4)
        was = new.copy()
        events = told(new, source)
        self.assertEqual([(e["name"], e["now"]) for e in events], [("phone", "own")])
        self.assertAlmostEqual(events[0]["at"] / SR, 8.0, delta=0.05)
        self.assertAlmostEqual(strength(new[2], RING, int(8.1 * SR), int(8.6 * SR)), 0.03, delta=0.004)
        self.assertTrue(np.array_equal(new[:, :7 * SR], was[:, :7 * SR]))
        self.assertTrue(np.array_equal(new[:, 11 * SR:], was[:, 11 * SR:]))

    def test_one_that_somebody_is_heard_over_is_a_made_one_at_the_same_moment(self):
        source, new = ring(ring(room(), RING, 8.0), MOAN, 7.8, 1.4, 0.05), room(4)
        events = told(new, source)
        self.assertEqual([(e["name"], e["now"]) for e in events], [("phone", "made")])
        a = int(8.0 * SR)
        self.assertLess(strength(new[2], MOAN, a, a + SR // 2), 0.0005)          # censorship first
        self.assertGreater(strength(new[2], RING, a, a + int(0.4 * SR)), 0.01)
        self.assertLess(db(new[2, a:a + SR // 20]), softscene.LOUDEST_DB + 1)

    def test_the_films_own_is_heard_from_more_than_one_beginning_before_it_is_put_back(self):
        """What the listener names hangs on where its window begins (scenebed.attend)."""
        def picky(mono, rate):                                # a moan only when it begins 0.2 to 0.45 s in
            m = hear(mono, rate)
            m[:, IDS[MOAN]] = 0.0
            loud = lambda a, b: strength(mono, MOAN, int(a * rate), int(b * rate)) > 0.005
            for k in range(len(m)):
                if loud(k + 0.45, k + 0.6) and not loud(k + 0.05, k + 0.2):
                    m[k, IDS[MOAN]] = 0.6
            return m
        source, new = ring(ring(room(), RING, 8.0), MOAN, 8.0, 0.6, 0.05), room(4)
        events = told(new, source, tag=picky)
        self.assertEqual([(e["name"], e["now"]) for e in events], [("phone", "made")])
        self.assertLess(strength(new[2], MOAN, int(8.1 * SR), int(8.5 * SR)), 0.001)

    def test_one_that_is_still_there_is_left_alone(self):
        source = ring(room(), RING, 8.0)
        new = source.copy()
        events = told(new, source)
        self.assertEqual([(e["name"], e["now"]) for e in events], [("phone", "own")])
        self.assertTrue(np.array_equal(new, source))

    def test_nothing_is_added_that_the_film_does_not_surely_have(self):
        source, new = ring(ring(room(), RING, 8.0), MOAN, 7.8, 1.4, 0.05), room(4)
        was = new.copy()
        events = told(new, source, tag=lambda m, r: hear(m, r, say=0.2))
        self.assertEqual([(e["name"], e["now"]) for e in events], [("phone", "lost")])
        self.assertTrue(np.array_equal(new, was))

    def test_knocking_that_goes_on_in_a_sex_scene_is_the_bed(self):
        source, new = room(), room(4)
        for k in range(6):
            ring(source, KNOCK, 5.0 + k, 0.1, 0.06)
        was = new.copy()
        events = told(new, source, bed=True)
        self.assertEqual(set(e["now"] for e in events), {"lost"})
        self.assertTrue(np.array_equal(new, was))
        once, new = ring(room(), KNOCK, 8.0, 0.1, 0.06), room(4)
        self.assertEqual([e["now"] for e in told(new, once, bed=True)], ["own"])

    def test_a_shot_never_comes_back_as_itself(self):
        source, new = ring(room(), SHOT, 8.0, level=0.3), room(4)
        events = told(new, source, never=scenebed.BODY + softscene.NEVER, violent=True)
        self.assertEqual([(e["name"], e["now"]) for e in events], [("shot", "softer")])
        a = int(8.0 * SR)
        self.assertGreater(strength(new[2], SHOT, a, a + SR // 5), 0.005)
        self.assertLess(db(new[2, a:a + SR // 20]), softscene.LOUDEST_DB + 1)
        self.assertEqual(told(room(4), source), [])      # a scene not filtered for it: not asked after

    def test_a_softer_shot_is_well_under_the_films_whatever_the_listener_says(self):
        """The rule holds by itself: here nothing tells the code that a shot may not be heard."""
        source, new = ring(room(), SHOT, 8.0, level=0.03), room(4)
        events = told(new, source, never=scenebed.BODY, violent=True)
        self.assertEqual([e["now"] for e in events], ["softer"])
        a = int(8.02 * SR)
        got = 20 * np.log10(strength(new[2], SHOT, a, a + SR // 5) / 0.03)
        self.assertAlmostEqual(got, -softscene.SOFTER_DB, delta=1.5)

    def test_a_gun_or_glass_nobody_is_sure_of_is_not_told_at_all(self):
        """MEASURED: a beating with no gun in the film reads Gunshot 0.27 and Breaking 0.34."""
        source = ring(room(), SHOT, 8.0, level=0.3)
        never = scenebed.BODY + softscene.NEVER
        faint = lambda mono, rate: hear(mono, rate, say=0.27)
        self.assertEqual(told(room(4), source, never=never, violent=True, tag=faint), [])

        def breaking(glass):
            def tag(mono, rate):
                m = hear(mono, rate)
                m[:, 470], m[:, 443] = m[:, SHOT_ID], m[:, SHOT_ID] * glass
                m[:, SHOT_ID] = 0.0
                return m
            return tag
        self.assertEqual(told(room(4), source, never=never, violent=True, tag=breaking(0.0)), [])
        self.assertEqual([e["name"] for e in told(room(4), source, never=never, violent=True,
                                                  tag=breaking(0.5))], ["glass"])

    def test_nothing_is_put_where_silence_has_to_stay(self):
        source, new = ring(room(), RING, 8.0), room(4)
        hole = (int(7.5 * SR), int(9.5 * SR))
        new[:, hole[0]:hole[1]] = 0.0
        events = told(new, source, holes=[hole])
        self.assertEqual([e["now"] for e in events], ["lost"])
        self.assertFalse(new[:, hole[0]:hole[1]].any())

    def test_a_silence_that_ends_just_before_it_stays_whole(self):
        source, new = ring(room(), RING, 8.0), room(4)
        hole = (int(7.0 * SR), int(7.995 * SR))
        new[:, hole[0]:hole[1]] = 0.0
        self.assertEqual([e["now"] for e in told(new, source, holes=[hole])], ["own"])
        self.assertFalse(new[:, hole[0]:hole[1]].any())

    def test_without_a_sound_of_its_kind_it_is_named_as_lost(self):
        source, new = ring(ring(room(), RING, 8.0), MOAN, 7.8, 1.4, 0.05), room(4)
        self.assertEqual([e["now"] for e in told(new, source, sounds=library(("shot",)))], ["lost"])
        self.assertEqual([e["now"] for e in told(new, source, sounds=None)], ["lost"])

    def test_a_ring_that_lasts_is_told_once(self):
        source, new = ring(room(), RING, 5.0, 6.0), room(4)
        self.assertEqual(len(told(new, source)), 1)


class NoShotTests(unittest.TestCase):
    def test_a_shot_that_went_with_its_stretch_is_another_sound(self):
        """In a scene that is muted, too: a soft shot is still a shot."""
        k = int(0.4 * SR)
        sounds = library()
        sounds.by_kind["thud"] = [np.sin(2 * np.pi * 120 * np.arange(k) / SR) * 1.4]
        source = ring(room(), SHOT, 8.0)
        never = scenebed.BODY + softscene.NEVER
        for said, name in (((), "thud"), ([(7 * SR, 9 * SR, "knock")], "knock")):
            new = room(4)
            row, = told(new, source, sounds=sounds, never=never, violent=True, instead=said)
            self.assertEqual((row["name"], row["now"], row["as"]), ("shot", "other", name))
            self.assertLess(strength(new[2], SHOT, int(8 * SR), int(8.4 * SR)), 0.001)
            self.assertGreater(strength(new[2], {"thud": 120, "knock": KNOCK}[name], int(8 * SR), int(8.4 * SR)), 0.005)

    def test_one_of_a_burst_that_is_told_already_is_not_told_twice(self):
        new, source = room(4), ring(room(), SHOT, 8.0)
        was = new.copy()
        self.assertEqual(told(new, source, never=softscene.NEVER, violent=True, instead=(), shots=[int(6.5 * SR)]), [])
        self.assertTrue(np.array_equal(new, was))


class MomentTests(unittest.TestCase):
    def test_it_starts_where_the_sound_does_and_ends_after_the_last_of_it(self):
        x = ring(ring(room(), KNOCK, 8.2, 0.1), KNOCK, 8.7, 0.1)
        at, end, _db = plotsounds.moment(x[FULL], 8 * SR, 9 * SR, 10 * SR, SR)
        self.assertAlmostEqual(at / SR, 8.2, delta=0.02)
        self.assertAlmostEqual(end / SR, 8.85, delta=0.04)

    def test_two_windows_that_both_hear_it_have_it_between_them(self):
        self.assertEqual(plotsounds.where((7, 8), 7), (8, 9))
        self.assertEqual(plotsounds.where((7, 7), 7), (7, 9))
        self.assertEqual(plotsounds.where((7, 12), 9), (9, 11))


if __name__ == "__main__":
    unittest.main()
