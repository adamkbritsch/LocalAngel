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


class ToldTests(unittest.TestCase):
    """The list tells of a shot (`gun`). FOUND in Pulp Fiction, 2026-12-29: at two of nine such places the listener
    named none, so nothing stood for it, and one at the very end of a black screen was never listened to."""

    def told(self, film, tag=hear, scene=SCENE, **kw):
        new, _holes, info = softscene.make(film.x, SR, NAMES, scene, film.parts, tag, soft_sounds(), **kw)
        return new, [(round(e["at"] / SR, 1), e["name"], e["now"]) for e in info["events"]]

    def deaf(self, mono, rate):
        return hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.0, 1.0)

    def bang(self, new, at):
        return strength(new[2], 5000, int(at * SR), int((at + 0.2) * SR))

    def test_a_shot_in_the_last_moment_of_a_scene_is_heard(self):
        f = Film(shots=[15.1])
        new, events = self.told(f, scene=(3 * SR, int(15.4 * SR)))
        self.assertEqual(events, [(15.1, "shot", "softer")])
        self.assertLess(self.bang(new, 15.1), 0.0008)

    def test_the_loudest_jump_is_the_shot_the_list_tells_of(self):
        f = Film(shots=[6.0], doors=[11.0])
        new, events = self.told(f, self.deaf, gun=True)
        self.assertEqual(events, [(6.0, "shot", "softer")])
        self.assertLess(self.bang(new, 6.0), 0.0008)
        self.assertEqual(self.told(f, self.deaf)[1], [], "nobody tells of one")
        self.assertEqual(self.told(f, self.deaf, gun=True, instead=[(9 * SR, 13 * SR, "thud")])[1], [(11.0, "shot", "other")], "it is where the list says")

    def test_a_quiet_one_counts_when_it_is_told_of(self):
        """Pulp Fiction, 1:23:00: the splitter left most of it with the voices, and no blow is that quiet."""
        f = Film(shots=[6.0])
        f.effects[2, 6 * SR:int(6.5 * SR)] *= 0.065
        f.x = f.music + f.speech + f.effects
        self.assertEqual(self.told(f, self.deaf)[1], [])
        self.assertEqual(self.told(f, self.deaf, gun=True)[1], [(6.0, "shot", "softer")])

    def test_what_the_listener_takes_for_a_blow_is_the_shot_then(self):
        def dull(mono, rate):
            m = hear(mono, rate)
            m[:, THUMP], m[:, SHOT] = m[:, SHOT], 0.0
            return m
        self.assertEqual(self.told(Film(shots=[6.0]), dull)[1], [(6.0, "thud", "softer")])
        self.assertEqual(self.told(Film(shots=[6.0]), dull, gun=True)[1], [(6.0, "shot", "softer")])

    def swelling(self):
        """A door at 5 s, and from 10 s on something like shots that no jump leads to, as on a television in the room."""
        f = Film(doors=[5.0])
        f.effects[2] += tone(5000, 0.004, 10 * SR, 13 * SR) * np.clip((np.arange(N) - 10 * SR) / (1.5 * SR), 0, 1)
        f.x = f.music + f.speech + f.effects
        return f, lambda mono, rate: hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.13, 1.0)

    def test_where_the_listener_half_hears_one_is_where_it_is(self):
        """Pulp Fiction, 1:22:59: 0.12 in the film's last two seconds, and the loudest jump was a car five seconds before."""
        f, faint = self.swelling()
        for how in ({}, {"instead": [(3 * SR, 15 * SR, "thud")]}):
            new, events = self.told(f, faint, gun=True, **how)
            self.assertEqual([e[1:] for e in events], [("shot", "other" if how else "softer")], how)
            self.assertTrue(9.0 < events[0][0] < 13.5, events)
            self.assertLess(self.bang(new, 12.0), 0.0008)
            self.assertTrue(np.array_equal(new[:, 5 * SR:6 * SR], f.x[:, 5 * SR:6 * SR]), "the door is the film's own")
        self.assertEqual(self.told(f, faint)[1], [], "nobody tells of one")

    def test_one_the_splitter_takes_for_a_voice_goes_all_the_same(self):
        """Pulp Fiction, 1:22:59: shot on a television, 15 dB over the hum, and the splitter had it with the voices. Which
        jump it is the listener says: the one without which he hears none. A word beside it is no louder and stays."""
        f = Film(shots=[12.0], talk=[(10.3, 11.2)], doors=[5.0])
        a, b = 12 * SR, int(12.5 * SR)
        f.speech[:, a:b] += f.effects[:, a:b]
        f.effects[:, a:b] = 0.0
        faint = lambda mono, rate: hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.13, 1.0)
        for how in ({}, {"instead": [(3 * SR, 15 * SR, "thud")]}):
            new, events = self.told(f, faint, gun=True, **how)
            self.assertEqual([(round(at), name, now) for at, name, now in events], [(12, "shot", "other" if how else "softer")], how)
            self.assertLess(self.bang(new, 12.0), 0.0008)
            for p, q in ((5, 6), (10.3, 11.2)):
                self.assertTrue(np.array_equal(new[:, int(p * SR):int(q * SR)], f.x[:, int(p * SR):int(q * SR)]), (p, how))
            self.assertGreater(strength(new[2], 120, a, a + SR // 10), 0.001, "and what stands for it is to be heard")

    def test_a_voice_over_a_shot_stays_where_the_shot_is_not_in_the_voices(self):
        f = Film(shots=[12.0], talk=[(11.5, 13.0)])
        faint = lambda mono, rate: hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.08, 1.0)
        new, events = self.told(f, faint, gun=True)
        self.assertEqual([(round(at), name, now) for at, name, now in events], [(12, "shot", "softer")])
        self.assertLess(self.bang(new, 12.0), 0.0008)
        a = 12 * SR
        self.assertAlmostEqual(strength(new[2], 700, a, a + SR // 4), strength(f.speech[2], 700, a, a + SR // 4), delta=0.002)

    def test_one_that_is_heard_is_enough(self):
        self.assertEqual(self.told(Film(shots=[6.0], doors=[11.0], ), gun=True)[1], [(6.0, "shot", "softer")])

    def test_where_nothing_jumps_it_is_named_as_lost(self):
        new, events = self.told(Film(), gun=True)
        self.assertEqual([e[1:] for e in events], [("shot", "lost")])
        self.assertTrue(np.array_equal(new[:, SCENE[0]:SCENE[1]], Film().x[:, SCENE[0]:SCENE[1]]))


class RoomTests(unittest.TestCase):
    """FOUND in Pulp Fiction at G, 1:52:45: 1.5 s after a soft shot in which every speaker but the centre was dead.
    The splitter gives the room to whichever part it likes, or to none, and it went with the shot."""

    def without_room(self, film, where):
        """Its splitter, with the room of the back speakers in no part from `where` seconds on."""
        def parts(x, rate, full):
            got = film.parts(x, rate, full)
            got["effects"][4:, int(where * SR):] = 0.0
            return got
        return parts

    def new(self, film, parts):
        return softscene.make(film.x, SR, NAMES, SCENE, parts, hear, soft_sounds())

    def test_a_room_the_splitter_kept_for_itself_goes_on_under_a_shot(self):
        f = Film(shots=[6.0], talk=[(5, 12)])
        new, holes, info = self.new(f, self.without_room(f, 0))
        self.assertEqual((holes, info["hits"]), ([], 1))
        room = db(f.effects[4])
        for a in np.arange(6.2, 6.4, 0.05):
            self.assertAlmostEqual(db(new[4, int(a * SR):int((a + 0.05) * SR)]), room, delta=5)
        self.assertLess(strength(new[2], 5000, int(6 * SR), int(6.4 * SR)), 0.0008)
        a, b = int(7.5 * SR), int(10.5 * SR)
        self.assertTrue(np.array_equal(new[:, a:b], f.x[:, a:b]), "nothing is added where nothing went")

    def test_a_scream_does_not_take_the_room_with_it(self):
        f = Film(screams=[(7.0, 9.0)])
        new, _holes, info = self.new(f, self.without_room(f, 0))
        self.assertEqual(info["cries"] > 0, True)
        self.assertLess(strength(new[2], 1900, int(7.2 * SR), int(8.8 * SR)), 0.001)
        self.assertAlmostEqual(db(new[4, int(7.5 * SR):int(8.5 * SR)]), db(f.effects[4]), delta=4)

    def test_a_room_that_is_there_is_not_made_louder(self):
        f = Film(shots=[6.0], talk=[(5, 12)])
        new, _holes, _info = self.new(f, f.parts)
        self.assertLess(db(new[4, int(6.2 * SR):int(6.4 * SR)]), db(f.effects[4]) + 1.5)

    def test_the_time_of_a_muted_word_is_never_measured(self):
        """The word is silence by then: measured with the rest, the room would come out as nothing."""
        f = Film(shots=[6.0])
        f.mute(int(3.0 * SR), int(5.9 * SR))
        f.mute(int(6.6 * SR), int(9.0 * SR))
        new, _holes, _info = self.new(f, self.without_room(f, 0))
        self.assertAlmostEqual(db(new[4, int(6.2 * SR):int(6.4 * SR)]), db(f.effects[4]), delta=5)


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

    def test_a_shot_the_splitter_left_in_the_talk_costs_that_stretch_and_the_room_goes_on(self):
        f = Film(shots=[6.0], talk=[(5, 12)])
        f.leak = 0.5
        new, holes, info = made(f)
        a = int(6 * SR)
        self.assertLess(strength(new[2], 5000, a, a + int(0.4 * SR)), 0.0008)
        self.assertGreater(info["unsafe"], 0)
        self.assertEqual(holes, [])                          # every mute has some sound in it
        self.assertGreater(db(new[4, a:a + SR]), db(f.effects[4]) - 6)
        self.assertGreater(strength(new[2], 120, a, a + SR // 10), 0.002)     # and the shot is still told
        self.assertGreater(strength(new[2], 700, int(10 * SR), int(11 * SR)), 0.04)
        self.assertTrue(any(p <= a < q for p, q in info["unheard"]), info["unheard"])   # the talk is not

    def test_a_shot_is_still_known_for_one_and_that_costs_the_scene_nothing(self):
        """The plot comes right after the censorship. What must be clean of violence is what is left of the
        FILM; the soft sound was listened to when it was chosen, and is held to its level."""
        f = Film(shots=[6.0], talk=[(5, 12)])
        k = int(0.4 * SR)
        bad = np.sin(2 * np.pi * 5000 * np.arange(k) / SR)
        sounds = softscene.Sounds({kind: [bad * 1.4] for kind in softscene.KINDS}, SR)
        new, holes, _info = made(f, sounds=sounds)
        self.assertEqual((holes, _info["bare"], _info["unsafe"]), ([], 0.0, 0.0))
        a, b = int(6 * SR), int(6.3 * SR)
        self.assertGreater(strength(new[2], 5000, a, b), 0.005)
        self.assertLess(db(new[2, a:b] - f.speech[2, a:b]), softscene.LOUDEST_DB + 1)
        self.assertAlmostEqual(strength(new[2], 700, a, b), 0.05, delta=0.004)


class PlotTests(unittest.TestCase):
    """What happened in the scene is told: each blow by the kind of sound it was, or named as lost."""

    def kind(self, **heard):
        row = np.zeros(527)
        for c, v in heard.items():
            row[int(c[1:])] = v
        return lambda seconds, armed=True: softscene._kind(row, seconds, armed)

    def test_what_stands_for_a_hit_is_of_its_own_kind(self):
        self.assertEqual(self.kind(c427=0.5, c426=0.4)(0.8), "shot")
        self.assertEqual(self.kind(c426=0.5, c427=0.45)(0.8), "shot")    # a gun, heard as an explosion too
        self.assertEqual(self.kind(c426=0.6, c427=0.1)(2.0), "boom")
        self.assertEqual(self.kind(c426=0.6, c427=0.1)(0.3), "shot")     # too short for an explosion
        self.assertEqual(self.kind(c443=0.5)(0.5), "glass")
        self.assertEqual(self.kind(c460=0.5)(0.3), "thud")
        self.assertEqual(self.kind(c467=0.5)(0.3), "thud")
        # MEASURED on Drive's lift scene, where a man is beaten and nobody has a gun: Gunshot 0.27,
        # and Breaking 0.34 with next to no Glass or Shatter.
        self.assertEqual(self.kind(c427=0.27, c460=0.11)(0.3, armed=False), "thud")
        self.assertEqual(self.kind(c470=0.34, c443=0.09)(0.3), "thud")

    def faint(self, until=99.0):
        """A listener that only half hears a gun, up to that second of the scene."""
        def tag(mono, rate):
            m = hear(mono, rate)
            rows = np.arange(len(m)) + 2.0 <= until
            m[rows, SHOT] *= 0.45
            return m
        return tag

    def test_a_gun_nobody_is_sure_of_is_no_shot(self):
        """Nothing is told that the film does not have: one sure shot in the scene is needed."""
        f = Film(shots=[6.0, 11.0])
        self.assertEqual([e["name"] for e in made(f, tag=self.faint())[2]["events"]], ["thud", "thud"])
        self.assertEqual([e["name"] for e in made(f, tag=self.faint(6.0))[2]["events"]], ["shot", "shot"])

    def test_a_gun_the_list_tells_of_needs_no_sure_listener(self):
        """MEASURED on Pulp Fiction: a real shot was Gunshot 0.27, as sure as a beating with no gun in it."""
        f = Film(shots=[6.0, 11.0])
        self.assertEqual([e["name"] for e in made(f, tag=self.faint(), gun=True)[2]["events"]], ["shot", "shot"])

    def test_a_beating_is_a_few_soft_blows(self):
        f = Film(shots=[6.0, 6.3, 6.6, 6.9, 7.2])
        self.assertEqual([round(e["at"] / SR, 1) for e in made(f, tag=self.faint())[2]["events"]], [6.0, 6.6, 7.2])
        self.assertEqual(len(made(f)[2]["events"]), 5)                          # shots are counted by who hears them

    def test_a_scream_in_the_last_moment_goes_as_well(self):
        """A scene is hardly ever whole seconds long, and nobody listens to what is left over: the
        last window speaks for it (as in scenebed.body_spans)."""
        f = Film(screams=[(14.0, 15.15)])
        new, _h, _i = softscene.make(f.x, SR, NAMES, (3 * SR, int(15.15 * SR)), f.parts, hear, soft_sounds())
        a, b = int(15.01 * SR), int(15.14 * SR)
        self.assertGreater(strength(f.x[2], 1900, a, b), 0.1)
        self.assertLess(strength(new[2], 1900, a, b), 0.001)

    def test_a_blow_in_a_films_first_moment_has_its_soft_one(self):
        def thumps(mono, rate):
            m = hear(mono, rate)
            m[:, THUMP], m[:, SHOT] = m[:, SHOT], 0.0
            return m
        f = Film(shots=[0.03])
        _n, _h, info = softscene.make(f.x, SR, NAMES, (0, 12 * SR), f.parts, thumps, soft_sounds())
        self.assertEqual(info["hits"], 1)
        self.assertEqual([(e["name"], e["now"]) for e in info["events"]], [("thud", "softer")])

    def test_what_is_left_between_two_whole_seconds_is_heard(self):
        """MEASURED on Drive: "Explosion" 0.40 in a scene that had none in windows on whole seconds."""
        def early(mono, rate):                                 # hears a shot in a window's first half second alone
            n = max(1, int(len(mono) / rate) - 1)
            m = np.zeros((n, 527))
            for k in range(n):
                a = int(k * rate)
                if a + rate // 2 <= len(mono) and strength(mono, 5000, a, a + rate // 2) > 0.001:
                    m[k, SHOT] = 0.6
            return m
        f = Film()
        a, b = int(8.6 * SR), int(8.9 * SR)                    # no jump: it swells, in the music
        f.music[2, a:b] += 0.05 * np.hanning(b - a) * np.sin(2 * np.pi * 5000 * np.arange(b - a) / SR)
        f.x = f.music + f.speech + f.effects
        new, _holes, _info = made(f, tag=early)
        self.assertGreater(strength(f.x[2], 5000, a, b), 0.02)
        self.assertLess(strength(new[2], 5000, a, b), 0.001)

    def test_what_had_no_edge_is_told_as_well(self):
        """Something violent that swells is no hit, and its whole stretch goes: one soft sound at
        its loudest moment says that it was there."""
        f = Film()
        a, b = 8 * SR, 10 * SR
        f.effects[2, a:b] += 0.05 * np.hanning(b - a) * np.sin(2 * np.pi * 5000 * np.arange(b - a) / SR)
        f.x = f.music + f.speech + f.effects
        new, _holes, info = made(f)
        self.assertGreater(info["bare"], 0)
        self.assertEqual([(e["name"], e["now"]) for e in info["events"]], [("shot", "softer")])
        self.assertAlmostEqual(info["events"][0]["at"] / SR, 9.0, delta=0.3)
        self.assertLess(strength(new[2], 5000, int(8.8 * SR), int(9.2 * SR)), 0.0008)

    def test_a_hit_whose_stretch_went_as_well_is_told_once(self):
        def bang(mono, rate):
            m = hear(mono, rate)
            m[:, 426], m[:, SHOT] = m[:, SHOT], 0.0             # Explosion: a long one would be a boom
            return m
        f = Film(shots=[6.0])
        f.leak = 0.3
        _new, _holes, info = made(f, tag=bang)
        self.assertGreater(info["bare"], 0)
        self.assertEqual([e["name"] for e in info["events"]], ["shot"])

    def test_every_blow_is_in_the_record_with_its_moment(self):
        _new, _holes, info = made(Film(shots=[6.0, 11.0], talk=[(5, 12)]))
        self.assertEqual([(e["name"], e["now"]) for e in info["events"]], [("shot", "softer")] * 2)
        for e, s in zip(info["events"], (6.0, 11.0)):
            self.assertAlmostEqual(e["at"] / SR, s, delta=0.03)

    def test_a_blow_under_a_muted_word_is_lost_and_said_so(self):
        f = Film(shots=[6.0, 11.0], talk=[(5, 12)])
        f.mute(int(10.95 * SR), int(11.6 * SR))
        _new, _holes, info = made(f)
        self.assertEqual([e["now"] for e in info["events"] if abs(e["at"] / SR - 6.0) < 0.1], ["softer"])
        self.assertFalse([e for e in info["events"] if e["now"] == "softer" and e["at"] > 10.9 * SR])

    def test_a_scream_that_went_is_in_the_record(self):
        _new, _holes, info = made(Film(talk=[(10, 13)], screams=[(6, 7)]))
        cries = [e for e in info["events"] if e["name"] == "cry"]
        self.assertEqual([e["now"] for e in cries], ["lost"])
        self.assertTrue(5 * SR <= cries[0]["at"] <= 7 * SR, cries)

    def test_a_shot_under_silence_that_has_to_stay_is_lost_and_said_to_be(self):
        def never(mono, rate):
            m = np.array(hear(mono, rate))
            m[2:5, SHOT] = 0.9
            return m
        new, holes, info = made(Film(shots=[7.0]), tag=never)
        self.assertTrue(any(a <= 7 * SR < b for a, b in holes), holes)
        self.assertEqual([(e["name"], e["now"]) for e in info["events"]], [("shot", "lost")])
        self.assertFalse(new[:, 7 * SR:int(7.4 * SR)].any())

    def test_the_library_has_every_kind_or_is_refused(self):
        import json, os, tempfile
        with tempfile.TemporaryDirectory() as d:
            (np.ones(4800) * 9000).astype("<i2").tofile(os.path.join(d, "s"))
            doc = {"file": "s", "rate": 24000, "sounds": [{"kind": "thud", "at": 0, "samples": 4800}]}
            with open(os.path.join(d, "SOUNDS.json"), "w") as f:
                json.dump(doc, f)
            with self.assertRaisesRegex(ValueError, "shot"):
                softscene.load_sounds(d, SR)


class NoShotTests(unittest.TestCase):
    """At the gentlest level no shot is heard, not even a soft one: another sound tells what happened (2026-12-29)."""

    def sounds(self, **more):
        """A door is 400 Hz here, and everything else 120."""
        k = int(0.4 * SR)
        y = np.sin(2 * np.pi * 400 * np.arange(k) / SR)
        return softscene.Sounds(dict(soft_sounds().by_kind, **dict({"door": [y * 1.4]}, **more)), SR)

    def told(self, film, instead=(), **kw):
        new, holes, info = made(film, sounds=kw.pop("sounds", self.sounds()), instead=[(int(a * SR), int(b * SR), n) for a, b, n in instead], **kw)
        self.assertEqual(holes, [])
        return new, [(round(e["at"] / SR, 1), e["name"], e["now"], e.get("as")) for e in info["events"]]

    def bang(self, new, at):
        return strength(new[2], 5000, int(at * SR), int((at + 0.3) * SR))

    def test_a_shot_is_what_the_list_says_happened_there(self):
        new, events = self.told(Film(shots=[6.0]), [(3, 17, "thud"), (5, 8, "door")])
        self.assertEqual(events, [(6.0, "shot", "other", "door")])
        a, b = int(6 * SR), int(6.3 * SR)
        self.assertGreater(strength(new[2], 400, a, b), 0.005)
        self.assertLess(self.bang(new, 6.0), 0.0008)
        self.assertLess(db(new[2, a:b]), softscene.LOUDEST_DB + 1)

    def test_where_the_list_says_nothing_something_drops(self):
        for instead in ((), [(9, 12, "door")], [(5, 8, "no such sound")]):
            self.assertEqual(self.told(Film(shots=[6.0]), instead)[1], [(6.0, "shot", "other", "thud")])

    def test_several_shots_in_a_row_are_one_body(self):
        new, events = self.told(Film(shots=[6.0, 7.1, 7.8, 9.4]))
        self.assertEqual(events, [(6.0, "shot", "other", "thud")])
        for at in (7.1, 7.8, 9.4):
            self.assertLess(self.bang(new, at), 0.0008)
            self.assertLess(db(new[2, int(at * SR):int((at + 0.3) * SR)]), -45)
        self.assertEqual([e[0] for e in self.told(Film(shots=[5.0, 11.0]))[1]], [5.0, 11.0])

    def test_it_lands_where_the_loudest_of_them_was(self):
        """FOUND in Drive, 1:01:15: something small went off a second before the blast, and the thud landed there."""
        f = Film(shots=[6.0, 7.5, 8.2])
        for at in (6.0, 8.2):
            f.effects[2, int(at * SR):int((at + 0.5) * SR)] *= 0.3
        f.x = f.music + f.speech + f.effects
        self.assertEqual(self.told(f)[1], [(7.5, "shot", "other", "thud")])

    def test_what_may_be_a_shot_is_none_here(self):
        """The listener names one at 0.08: nothing at the other levels, too much where none may be heard."""
        faint = lambda mono, rate: hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.13, 1.0)
        f = Film(shots=[6.0])
        self.assertLess(self.bang(self.told(f, tag=faint)[0], 6.0), 0.0008)
        self.assertGreater(self.bang(made(f, tag=faint)[0], 6.0), 0.02)

    def test_a_shot_beside_a_muted_word_is_not_let_in_at_the_word(self):
        """Pulp Fiction, 1:52:47.0: what was taken out faded back in just before the word, 20 ms of a gunfight at -10 dB."""
        for a, b, at in ((6.1, 7.0, 6.1), (5.5, 6.03, 6.03)):
            f = Film(shots=[6.0])
            f.mute(int(a * SR), int(b * SR))
            i, k = int(at * SR), int(0.015 * SR)
            i = i - k if at == a else i
            film = strength(f.x[2], 5000, i, i + k)
            self.assertGreater(film, 0.03)
            for kw in ({"instead": []}, {}):
                self.assertLess(strength(made(f, **kw)[0][2], 5000, i, i + k), film / 20, (a, b, kw))

    def test_a_bang_that_only_a_single_second_shows_goes_too(self):
        """Pulp Fiction, 1:31:48: a clatter in the last moment of a scene, 0.07 in two seconds of sound and 0.29 in one."""
        f = Film(shots=[14.6])
        deaf = lambda mono, rate: hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.0, 1.0)
        self.assertGreater(self.bang(self.told(f, tag=deaf)[0], 14.6), 0.02)
        deaf.second = lambda mono, rate: hear(mono, rate) * 0.5
        self.assertLess(self.bang(self.told(f, tag=deaf)[0], 14.6), 0.0008)
        self.assertGreater(self.bang(made(f, tag=deaf)[0], 14.6), 0.02, "where a shot may be heard nobody asks")

    def test_talk_does_not_go_for_what_may_be_a_shot(self):
        """MEASURED: 3 s of two men talking in a car (0.06 to 0.10) went with it."""
        def car(mono, rate):
            m = hear(mono, rate)
            m[:, SHOT] = np.where(m[:, SPEECH] > 0.5, 0.08, 0.0)
            return m
        f = Film(talk=[(6, 9)])
        new, holes, info = made(f, tag=car, instead=[])
        self.assertEqual((holes, info["unheard"]), ([], []))
        self.assertAlmostEqual(strength(new[2], 700, 7 * SR, 8 * SR), 0.05, delta=0.004)

    def test_a_take_that_sounds_like_a_shot_is_not_used(self):
        """The listener hears each where it lands; another take, then something that drops, then nothing."""
        k = int(0.4 * SR)
        bad, good = (np.sin(2 * np.pi * hz * np.arange(k) / SR) * 1.4 for hz in (5000, 400))
        for doors in ([bad, good], [good, bad]):
            new, events = self.told(Film(shots=[6.0]), [(5, 8, "door")], sounds=self.sounds(door=doors))
            self.assertEqual(events, [(6.0, "shot", "other", "door")])
            self.assertLess(self.bang(new, 6.0), 0.0008)
        self.assertEqual(self.told(Film(shots=[6.0]), [(5, 8, "door")], sounds=self.sounds(door=[bad]))[1], [(6.0, "shot", "other", "thud")])
        new, events = self.told(Film(shots=[6.0]), [(5, 8, "door")], sounds=self.sounds(door=[bad], thud=[bad]))
        self.assertEqual(events, [(6.0, "shot", "lost", None)])
        self.assertLess(self.bang(new, 6.0), 0.0008)

    def test_a_blow_is_what_it_is_at_every_level(self):
        half = lambda mono, rate: hear(mono, rate) * np.where(np.arange(527) == SHOT, 0.45, 1.0)
        self.assertEqual([e[1:] for e in self.told(Film(shots=[6.0]), tag=half)[1]], [("thud", "softer", None)])

    def test_with_no_splitter_the_shot_goes_and_the_room_goes_on(self):
        f = Film(shots=[6.0])
        f.parts = softscene.whole
        new, events = self.told(f)
        self.assertEqual(events, [(6.0, "shot", "other", "thud")])
        self.assertLess(self.bang(new, 6.0), 0.0008)
        a, b = int(6.45 * SR), int(6.7 * SR)
        self.assertAlmostEqual(db(new[0, a:b]), db(f.x[0, int(3 * SR):int(4 * SR)]), delta=3)
        for a, b in ((3.0, 4.4), (8.4, 15.0)):
            self.assertTrue(np.array_equal(new[:, int(a * SR):int(b * SR)], f.x[:, int(a * SR):int(b * SR)]))


class LibraryTests(unittest.TestCase):
    """The sounds in the repo (softsounds/), which a deploy brings along because they are in here."""

    def test_it_is_whole_and_has_every_kind_that_is_asked_for(self):
        import hashlib
        import json
        import os

        import plotsounds
        folder = os.path.join(os.path.dirname(os.path.abspath(softscene.__file__)), "softsounds")
        with open(os.path.join(folder, "SOUNDS.json")) as f:
            doc = json.load(f)
        with open(os.path.join(folder, doc["file"]), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), doc["sha256"])
        sounds = softscene.load_sounds(folder, SR)
        for kind in softscene.KINDS + tuple(plotsounds.GROUPS):
            self.assertTrue(sounds.by_kind.get(kind), kind)
            for y in sounds.by_kind[kind]:
                self.assertTrue(np.isfinite(y).all())
                self.assertAlmostEqual(softscene._loudest(y, SR), 1.0, delta=0.05)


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
