"""A sex scene's sound without its people, with the models stood in for."""
import unittest

import numpy as np

import scenebed

SR = 48000
NAMES = ["FL", "FR", "FC", "LFE", "BL", "BR"]
TALK = 700.0


def room(seconds, level=0.003, seed=1):
    return np.random.default_rng(seed).standard_normal((6, int(seconds * SR))) * level


def talk(seconds, level=0.2):
    v = np.zeros((6, int(seconds * SR)))
    v[2] = level * np.sin(2 * np.pi * TALK * np.arange(v.shape[1]) / SR)
    return v


class Model(object):
    """Takes out exactly the voice it was told is there, wherever it is handed the film."""

    def __init__(self, x, voice, misses=0.0):
        self.x, self.voice, self.misses = x, voice, misses
        self.asked = []

    def __call__(self, part, rate, pairs):
        self.asked.append(part.shape[1])
        t = np.arange(part.shape[1])
        c, s = np.cos(2 * np.pi * TALK * t / SR), np.sin(2 * np.pi * TALK * t / SR)
        out = np.zeros_like(part)
        k = SR // 10                                     # the tone, a tenth of a second at a time
        for a in range(0, part.shape[1], k):
            w = slice(a, min(part.shape[1], a + k))
            m = len(t[w])
            out[2, w] = 2.0 / m * ((part[2, w] * c[w]).sum() * c[w] + (part[2, w] * s[w]).sum() * s[w])
        out *= 1.0 - self.misses
        return part - out, out


def nothing(mono, rate):
    return np.zeros((max(1, int(len(mono) / rate) - 1), 527))


def tone(x, a, b):
    seg = x[2, a:b]
    t = np.arange(b - a)
    return 2.0 / len(seg) * abs((seg * np.exp(-2j * np.pi * TALK * t / SR)).sum())


class PureTests(unittest.TestCase):
    def test_the_ids_are_a_bodys_and_never_music(self):
        for i in (0, 24, 26, 38, 41, 44, 45, 54, 467, 486):   # speech whimper sigh groan breathing
            self.assertIn(i, scenebed.BODY)                   # gasp pant chewing slap creak
        for i in (27, 30, 36, 64, 137, 500):                  # singing chant rapping heart music
            self.assertNotIn(i, scenebed.BODY)

    def test_holes_come_out_and_long_stretches_are_cut(self):
        self.assertEqual(scenebed.without((0, 100), [(20, 30), (25, 40), (90, 120)]),
                         [(0, 20), (40, 90)])
        self.assertEqual(scenebed.pieces((0, 100), [(20, 30)], 40, 5), [(0, 20), (30, 65), (65, 100)])
        self.assertEqual(scenebed.pieces((0, 100), [(3, 97)], 40, 5), [])

    def test_the_silences_are_found_on_every_speaker_together(self):
        x = np.ones((2, 1000))
        x[:, 100:300] = 0
        x[0, 500:700] = 0                                     # one speaker resting is no mute
        x[:, 900:905] = 0
        self.assertEqual(scenebed.silences(x, 50), [(100, 300)])

    def test_the_listener_gets_16_khz_with_nothing_folded_back(self):
        t = np.arange(2 * SR) / SR
        low = scenebed.for_listening(np.sin(2 * np.pi * 1000 * t), SR)
        self.assertEqual(len(low), 2 * 16000)
        want = np.sin(2 * np.pi * 1000 * np.arange(len(low)) / 16000)
        self.assertLess(abs(low[200:-200] - want[200:-200]).max(), 0.02)
        high = scenebed.for_listening(np.sin(2 * np.pi * 11000 * t), SR)      # would fold to 5 kHz
        self.assertLess(abs(high[200:-200]).max(), 0.01)
        self.assertRaises(ValueError, scenebed.for_listening, np.zeros(10), 44100)

    def test_a_named_sound_marks_its_whole_window(self):
        m = np.zeros((10, 527))
        m[3, 54] = 0.4
        m[4, 41] = 0.11
        m[7, 137] = 0.9                                       # music
        self.assertEqual(scenebed.body_spans(m, 100, 1050), [(300, 600)])
        self.assertEqual(scenebed.body_spans(np.zeros((0, 527)), 100, 100), [])


class MakeTests(unittest.TestCase):
    def scene(self, seconds=60, at=(3, 57), misses=0.0, tag=nothing, words=()):
        bg, v = room(seconds), talk(seconds)
        x = bg + v
        for a, b in words:
            x[:, int(a * SR):int(b * SR)] = 0
        model = Model(x, v, misses)
        lo, hi = int(at[0] * SR), int(at[1] * SR)
        return bg, x, model, scenebed.make(x, SR, NAMES, (lo, hi), model, tag)

    def test_the_voice_goes_and_the_room_stays(self):
        bg, x, model, (bed, voice, holes, info) = self.scene()
        a, b = 10 * SR, 50 * SR
        self.assertLess(tone(bed, a, b), 0.001 * tone(x, a, b))
        for c in range(6):                                    # the bass speaker and the rears too
            self.assertGreater(np.corrcoef(bed[c, a:b], bg[c, a:b])[0, 1], 0.98, NAMES[c])
        self.assertEqual(holes, [])
        self.assertEqual(info["replaced"], 0)
        self.assertGreater(tone(voice, a, b), 0.19)
        self.assertLessEqual(max(model.asked), int(46.01 * SR))       # never the scene at once

    def test_a_sound_that_is_no_voice_is_replaced_by_the_room(self):
        heard = []

        def slap(mono, rate):
            m = nothing(mono, rate)
            if not heard:                                     # and gone once it is replaced
                m[20, 467] = 0.5
            heard.append(1)
            return m
        bg, _x, _m, (bed, _v, holes, info) = self.scene(tag=slap)
        a, b = (3 + 20) * SR, (3 + 22) * SR
        self.assertEqual(info["replaced"], 2.0)
        self.assertEqual(holes, [])
        self.assertLess(abs(np.corrcoef(bed[0, a:b], bg[0, a:b])[0, 1]), 0.1)   # not the film
        level = 10 * np.log10((bed[0, a + SR // 4:b - SR // 4] ** 2).mean() / (bg[0] ** 2).mean())
        self.assertLess(abs(level), 3.0)                                        # but as loud
        self.assertGreater(np.corrcoef(bed[0, b + SR:b + 5 * SR], bg[0, b + SR:b + 5 * SR])[0, 1], .99)

    def test_what_still_sounds_like_somebody_goes_silent(self):
        def always(mono, rate):
            m = nothing(mono, rate)
            m[20, 41] = 0.5
            return m
        _bg, _x, _m, (bed, _v, holes, info) = self.scene(tag=always)
        a, b = (3 + 20) * SR, (3 + 22) * SR
        self.assertEqual(holes, [(a, b)])
        self.assertEqual(info["silent"], 2.0)
        self.assertFalse(bed[:, a:b].any())
        self.assertTrue(bed[:, b + SR:b + 2 * SR].any())

    def test_nothing_is_written_outside_the_scene_and_its_edges_come_up_from_nothing(self):
        _bg, _x, _m, (bed, _v, _h, _i) = self.scene()
        self.assertFalse(bed[:, :3 * SR].any())
        self.assertFalse(bed[:, 57 * SR:].any())
        self.assertLess(abs(bed[0, 3 * SR:3 * SR + 8]).max(), 0.0005)
        self.assertLess(abs(bed[0, 57 * SR - 8:57 * SR]).max(), 0.0005)

    def test_a_voice_the_model_did_not_get_out_is_not_kept(self):
        """The second look: half the voice is still there, so nothing of it may play."""
        _bg, _x, _m, (bed, _v, holes, info) = self.scene(misses=0.5)
        self.assertEqual(info["replaced"], info["seconds"])
        self.assertEqual(holes, [(3 * SR, 57 * SR)])
        self.assertFalse(bed[:, 3 * SR:57 * SR].any())

    def test_a_muted_word_stays_a_hole(self):
        _bg, _x, _m, (bed, _v, holes, _i) = self.scene(words=[(20.0, 20.6)])
        self.assertEqual(holes, [(20 * SR, int(20.6 * SR))])
        self.assertFalse(bed[:, 20 * SR:int(20.6 * SR)].any())

    def test_a_scene_that_is_all_body_sound_is_all_hole(self):
        def everywhere(mono, rate):
            m = nothing(mono, rate)
            m[:, 45] = 0.9
            return m
        _bg, _x, _m, (bed, _v, holes, _i) = self.scene(seconds=12, at=(0, 12), tag=everywhere)
        self.assertEqual(holes, [(0, 12 * SR)])
        self.assertFalse(bed.any())


if __name__ == "__main__":
    unittest.main()
