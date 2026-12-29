"""A very violent scene's sound with the violence taken out of it, the models stood in for."""
import unittest

import numpy as np

import softscene

SR = 48000
NAMES = ["FL", "FR", "FC", "LFE", "BL", "BR"]
FULL = [0, 1, 2, 4, 5]
SCENE = (3 * SR, 15 * SR)
N = 18 * SR
SHOT, THUMP, SPEECH, SCREAM, YELL = 427, 460, 0, 14, 11


def tone(hz, level, a=0, b=N):
    out = np.zeros(N)
    out[a:b] = level * np.sin(2 * np.pi * hz * np.arange(b - a) / SR)
    return out


def strength(y, hz, a, b):
    t = np.arange(b - a)
    return 2.0 / (b - a) * abs((y[a:b] * np.exp(-2j * np.pi * hz * t / SR)).sum())


def db(y):
    return 10 * np.log10(float((np.asarray(y) ** 2).mean()) + 1e-20)


class Film(object):
    """A film whose parts are known: music at 300 Hz, talk at 700, a room, and shots that are
    a burst of noise with 5 kHz in it."""

    def __init__(self, shots=(), talk=(), screams=(), doors=(), shot_db=-14.0):
        rng = np.random.default_rng(5)
        self.shots = [int(s * SR) for s in shots]
        self.music, self.speech, self.effects = (np.zeros((6, N)) for _ in range(3))
        self.music[0] = self.music[1] = tone(300, 0.02)
        self.effects[FULL] = rng.standard_normal((5, N)) * 0.0015
        self.effects[3] = tone(40, 0.002)
        for a, b in talk:
            self.speech[2] += tone(700, 0.05, int(a * SR), int(b * SR))
        for a, b in screams:
            self.speech[2] += tone(1900, 0.2, int(a * SR), int(b * SR))
        k = int(0.5 * SR)
        for s in list(self.shots) + [int(d * SR) for d in doors]:
            burst = rng.standard_normal(k) * 10 ** (shot_db / 20) * np.exp(-np.arange(k) / (0.08 * SR))
            if s in self.shots:
                burst += 0.1 * np.sin(2 * np.pi * 5000 * np.arange(k) / SR) * np.exp(-np.arange(k) / (0.15 * SR))
            self.effects[2, s:s + k] += burst
            self.effects[3, s:s + k] += 0.3 * np.sin(2 * np.pi * 45 * np.arange(k) / SR)
        self.x = self.music + self.speech + self.effects
        self.leak = 0.0

    def mute(self, a, b):
        self.x[:, a:b] = 0.0

    def parts(self, x, rate, full):
        quiet = ~x.any(axis=0)
        s, m, e = self.speech + self.leak * self.effects, self.music, self.effects * (1 - self.leak)
        out = []
        for p in (s, m, e):
            p = p.copy()
            p[:, quiet] = 0
            p[3] = 0
            out.append(p)
        return dict(zip(("speech", "music", "effects"), out))


def hear(mono, rate):
    """Names what it hears by pitch: 5 kHz is a gunshot, 700 talk, 1900 a scream, 2300 a yell."""
    n = max(1, int(len(mono) / rate) - 1)
    m = np.zeros((n, 527))
    for k in range(n):
        for i in range(8):
            a = int((k + i * 0.25) * rate)
            if a + rate // 4 > len(mono):
                break
            for hz, c, least in ((5000, SHOT, 0.0008), (700, SPEECH, 0.002), (1900, SCREAM, 0.004),
                                 (2300, YELL, 0.004)):
                if strength(mono, hz, a, a + rate // 4) > least:
                    m[k, c] = 0.6
    return m


def soft_sounds():
    k = int(0.4 * SR)
    y = np.sin(2 * np.pi * 120 * np.arange(k) / SR) * np.exp(-np.arange(k) / (0.1 * SR))
    y = y / np.sqrt((y[:SR // 20] ** 2).mean())
    return softscene.Sounds({kind: [y, -y] for kind in softscene.KINDS}, SR)


def made(film, **kw):
    return softscene.make(film.x, SR, NAMES, SCENE, film.parts, kw.pop("tag", hear),
                          kw.pop("sounds", soft_sounds()), **kw)


class ClassTests(unittest.TestCase):
    def test_the_ids_are_violence_and_never_an_engine_or_a_step(self):
        for i in (426, 427, 428, 429, 436, 443, 466, 467, 468, 469):  # explosion gunshot ... smash
            self.assertIn(i, softscene.NEVER)
        for i in (0, 53, 300, 307, 348, 435, 459, 500):     # speech walk vehicle car door eruption
            self.assertNotIn(i, softscene.VIOLENT)          # (what an engine reads as) whoosh silence
        self.assertIn(THUMP, softscene.VIOLENT)             # a blow is taken out for it, and
        self.assertNotIn(THUMP, softscene.NEVER)            # a soft thud may sound like one


class CalmTests(unittest.TestCase):
    def test_a_scene_with_nothing_violent_in_it_is_the_films_own_sound_to_the_sample(self):
        f = Film(talk=[(5, 9)], doors=[10])
        new, holes, info = made(f)
        lo, hi = SCENE
        self.assertTrue(np.array_equal(new[:, lo:hi], f.x[:, lo:hi]))
        self.assertFalse(new[:, :lo].any() or new[:, hi:].any())
        self.assertEqual((holes, info["hits"], info["changed"]), ([], 0, 0.0))


class ShotTests(unittest.TestCase):
    def setUp(self):
        self.f = Film(shots=[6.0, 11.0], talk=[(5, 12)])
        self.new, self.holes, self.info = made(self.f)

    def test_the_shot_is_gone_and_the_music_and_the_talk_are_not(self):
        a, b = int(6.0 * SR), int(6.4 * SR)
        self.assertGreater(strength(self.f.x[2], 5000, a, b), 0.02)
        self.assertLess(strength(self.new[2], 5000, a, b), 0.0008)
        self.assertAlmostEqual(strength(self.new[0], 300, a, b), 0.02, delta=0.002)
        self.assertAlmostEqual(strength(self.new[2], 700, a, b), 0.05, delta=0.004)
        self.assertEqual(self.info["hits"], 2)

    def test_a_soft_sound_lands_when_the_shot_did(self):
        for s in (6.0, 11.0):
            a = int(s * SR)
            low = [strength(self.new[2], 120, a + k * SR // 50, a + (k + 1) * SR // 50 * 1)
                   for k in range(-5, 6)]
            before, after = max(low[:4]), max(low[5:8])
            self.assertGreater(after, 5 * before, (s, low))

    def test_it_is_softer_than_the_shot_and_never_loud(self):
        a, b = int(6.0 * SR), int(6.05 * SR)
        was, now = db(self.f.x[2, a:b]), db(self.new[2, a:b] - self.f.speech[2, a:b])
        self.assertLess(now, was - softscene.SOFTER_DB + 1)
        self.assertLess(now, softscene.LOUDEST_DB + 1)

    def test_the_bass_speaker_rests_while_a_shot_is_out(self):
        self.assertFalse(self.new[3, int(6.02 * SR):int(6.2 * SR)].any())
        a, b = int(8 * SR), int(9 * SR)
        self.assertTrue(np.array_equal(self.new[3, a:b], self.f.x[3, a:b]))

    def test_everything_between_the_shots_is_the_films_own(self):
        a, b = int(7.5 * SR), int(10.5 * SR)
        self.assertTrue(np.array_equal(self.new[:, a:b], self.f.x[:, a:b]))

    def test_the_room_does_not_drop_out_under_a_shot(self):
        a, b = int(6.25 * SR), int(6.35 * SR)
        room = db(self.f.effects[4, int(7.5 * SR):int(8.5 * SR)])
        self.assertAlmostEqual(db(self.new[4, a:b]), room, delta=5)

    def test_the_same_scene_is_made_the_same_twice(self):
        again, _h, _i = made(self.f)
        self.assertTrue(np.array_equal(again, self.new))


class VoiceTests(unittest.TestCase):
    def test_a_scream_goes_and_the_talk_beside_it_stays(self):
        f = Film(talk=[(10, 13)], screams=[(6, 7)])
        new, _holes, info = made(f)
        self.assertLess(strength(new[2], 1900, int(6 * SR), int(7 * SR)), 0.004)
        self.assertAlmostEqual(strength(new[2], 700, int(11 * SR), int(12.5 * SR)), 0.05, delta=0.004)
        self.assertGreater(info["cries"], 0)

    def test_a_shouted_line_is_said_so_and_is_turned_down_not_lost(self):
        f = Film(talk=[(9, 10)])
        f.speech[2] += tone(700, 0.3, 6 * SR, 7 * SR) + tone(2300, 0.1, 6 * SR, 7 * SR)
        f.x = f.music + f.speech + f.effects
        new, _holes, info = made(f)
        left = strength(new[2], 700, int(6.2 * SR), int(6.8 * SR))
        self.assertGreater(left, 0.03)
        self.assertLess(left, 0.3 * 10 ** (-softscene.SHOUT_DOWN_DB / 20) + 0.01)
        self.assertTrue(any(a <= 6 * SR and b >= 7 * SR for a, b in info["shouted"]), info["shouted"])


class RuleTests(unittest.TestCase):
    def test_a_muted_word_stays_silent_and_is_a_hole(self):
        f = Film(shots=[6.0], talk=[(5, 12)])
        a, b = int(6.1 * SR), int(6.5 * SR)
        f.mute(a, b)
        new, holes, _info = made(f)
        self.assertFalse(new[:, a:b].any())
        self.assertIn((a, b), holes)

    def test_a_shot_the_splitter_left_in_the_talk_costs_the_music_and_effects_then_the_window(self):
        f = Film(shots=[6.0], talk=[(5, 12)])
        f.leak = 0.5
        new, holes, info = made(f)
        self.assertLess(strength(new[2], 5000, int(6 * SR), int(6.4 * SR)), 0.0008)
        self.assertGreater(info["unsafe"], 0)
        self.assertTrue(any(a <= 6 * SR < b for a, b in holes))
        self.assertGreater(strength(new[2], 700, int(10 * SR), int(11 * SR)), 0.04)

    def test_a_soft_sound_that_reads_as_a_shot_is_left_out_and_the_rest_kept(self):
        f = Film(shots=[6.0], talk=[(5, 12)])
        k = int(0.4 * SR)
        bad = np.sin(2 * np.pi * 5000 * np.arange(k) / SR)
        sounds = softscene.Sounds({kind: [bad * 1.4] for kind in softscene.KINDS}, SR)
        new, holes, _info = made(f, sounds=sounds)
        self.assertEqual(holes, [])
        self.assertLess(strength(new[2], 5000, int(6 * SR), int(6.4 * SR)), 0.0008)
        self.assertAlmostEqual(strength(new[2], 700, int(6 * SR), int(6.4 * SR)), 0.05, delta=0.004)


class SaidAgainTests(unittest.TestCase):
    def test_a_line_that_is_said_again_is_taken_out_and_the_room_goes_on(self):
        """The voices chat says a shouted line again, calmly: the film's own goes, whatever the
        listener makes of it, and nothing else of the scene does."""
        n = 8 * SR
        t = np.arange(n) / SR
        room = np.random.default_rng(1).standard_normal((1, n)) * 10 ** (-50 / 20.0)
        said = np.zeros((1, n))
        said[0, 3 * SR:4 * SR] = 0.05 * np.sin(2 * np.pi * 700 * t[3 * SR:4 * SR])
        x = room + said
        parts = lambda *_a: {"speech": said, "music": np.zeros_like(x), "effects": room}
        calm = lambda mono, rate: np.zeros((max(1, int(len(mono) / rate) - 1), 527))
        new, holes, info = softscene.make(x, SR, ["FC"], (0, n), parts, calm, soft_sounds(),
                                          replaced=[(3 * SR, 4 * SR)])
        self.assertEqual(holes, [])
        self.assertEqual(info["replaced"], 1)
        tone = lambda y: 2.0 / SR * abs((y[0, 3 * SR:4 * SR] * np.exp(-2j * np.pi * 700 * t[:SR])).sum())
        self.assertGreater(tone(x), 0.04)
        self.assertLess(tone(new), 0.001)
        self.assertGreater(new[0, 3 * SR:4 * SR].std(), room.std() * 0.9)
        self.assertTrue(np.array_equal(new[0, :2 * SR], x[0, :2 * SR]))


if __name__ == "__main__":
    unittest.main()
