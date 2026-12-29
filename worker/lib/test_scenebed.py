# PARTS 3
"""A sex scene's sound without its people, with the models stood in for."""
import functools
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


@functools.lru_cache(None)
def turning(f, n):
    return np.exp(-2j * np.pi * f * np.arange(n) / SR)


def strength(w, f):
    """How strong the tone `f` is in `w`."""
    return 2.0 / len(w) * abs(np.dot(w, turning(f, len(w))))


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
        self.assertEqual(scenebed.body_spans(m, 100, 1050, hop=0.25), [(75, 300)])
        m[9, 41] = 0.11                                       # after the last window nobody listens
        self.assertEqual(scenebed.body_spans(m, 100, 1130), [(300, 600), (900, 1130)])

    def test_the_listener_begins_anew_four_times_a_second(self):
        def tag(mono, rate):                                  # each window says where it begins
            return np.array([[mono[int(k * rate)]] for k in range(max(1, int(len(mono) / rate) - 1))])
        for seconds, windows, last in ((10.0, 33, []), (3.1, 5, [1.1]), (2.4, 2, [0.4]), (2.27, 2, []), (2.0, 1, []), (0.5, 1, [])):
            begins = scenebed.attend(tag, np.arange(int(seconds * 1000)) / 1000.0, 1000)[:, 0]
            want = list(0.25 * np.arange(windows)) + last         # and one that ends where the sound does
            self.assertTrue(len(begins) == len(want) and np.allclose(begins, want), (seconds, begins))


class BedTests(unittest.TestCase):
    def matrix(self, *windows):
        m = np.zeros((20, 527))
        for k in windows:
            m[k, 359] = 0.4
        return m

    def test_knocks_that_go_on_are_taken_out_with_the_people(self):
        self.assertEqual(scenebed.bed_spans(self.matrix(3, 9), SR, 20 * SR), [])
        self.assertEqual(scenebed.bed_spans(self.matrix(3, 4, 6, 7), SR, 20 * SR), [(3 * SR, 9 * SR)])
        last = len(self.matrix(3)) - 1                        # and what comes after the last window with it
        n = (last + 2) * SR + SR // 2
        self.assertEqual(scenebed.bed_spans(self.matrix(last - 4, last - 3, last - 1, last), SR, n),
                         [((last - 4) * SR, n)])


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

    def test_a_bed_against_the_wall_goes_with_the_people(self):
        """Knocking that goes on, in a scene with people in bed: no class of a body, and theirs."""
        heard = []

        def knocks(mono, rate):
            m = nothing(mono, rate)
            if not heard:
                m[20:25, 359] = 0.4
            heard.append(1)
            return m
        _bg, x, model, (_bed, _v, holes, info) = self.scene(tag=knocks)
        self.assertEqual((info["replaced"], holes), (6.0, []))
        del heard[:]
        info = scenebed.make(x, SR, NAMES, (3 * SR, 57 * SR), model, knocks, bed=False)[3]
        self.assertEqual(info["replaced"], 0)                 # nobody is in a bed in a drug scene

    def test_a_gasp_between_two_whole_seconds_is_heard(self):
        """MEASURED on Pulp Fiction: windows that began on whole seconds of the scene heard nobody in
        it any more; a quarter of a second to three quarters later there was talk at 0.29."""
        def near_the_start(mono, rate):
            m = nothing(mono, rate)
            for k in range(len(m)):
                if strength(mono[int(k * rate):int((k + 0.5) * rate)], 3000.0) > 0.003:
                    m[k, 44] = 0.3
            return m
        bg, v = room(60), talk(60)
        a = int(20.6 * SR)
        bg[2, a:a + 14400] += 0.05 * np.sin(2 * np.pi * 3000.0 * np.arange(14400) / SR)
        gasp = lambda x: strength(x[2, a:a + 14400], 3000.0)
        bed, _v, holes, info = scenebed.make(bg + v, SR, NAMES, (3 * SR, 57 * SR), Model(bg + v, v), near_the_start)
        self.assertGreater(gasp(bg), 0.045)
        self.assertLess(gasp(bed), 0.002)
        self.assertEqual(holes, [])
        self.assertTrue(2.0 <= info["replaced"] <= 3.0, info)

    def owl(self, pause=False, mistaken=0.0):
        """A moan's last tone at 23 to 25 s, which the model leaves; and with `pause`, one more at
        41 s, where nobody talks, so that the film itself is heard to have it. `mistaken`: how much
        of an owl the listener takes the talk itself for."""
        def hears(mono, rate):
            m = nothing(mono, rate)
            for k in range(len(m)):
                w = mono[int(k * rate):int((k + 2) * rate)]
                has = lambda f: strength(w, f)
                if has(TALK) > 0.002:
                    m[k, 0] = 0.7                                    # talk drowns everything else
                    m[k, 119] = mistaken
                elif has(1350.0) > 0.0002:
                    m[k, 119] = 0.22
            return m
        bg, v = room(60), talk(60)
        t = np.arange(bg.shape[1]) / SR
        call = 0.004 * np.sin(2 * np.pi * 1350.0 * t) * ((t >= 23) & (t < 25))
        if pause:
            v[:, 39 * SR:45 * SR] = 0.0
            call += 0.004 * np.sin(2 * np.pi * 1350.0 * t) * ((t >= 41) & (t < 43))
        bg[2] += call
        x = bg + v
        return bg, scenebed.make(x, SR, NAMES, (3 * SR, 57 * SR), Model(x, v), hears)

    def call(self, x, at):
        return strength(x[2, at * SR:(at + 2) * SR], 1350.0)

    def test_an_animal_the_film_does_not_have_is_the_last_of_a_voice(self):
        """MEASURED on Pulp Fiction: faint tones of a moan were an owl and a bird."""
        bg, (bed, _v, holes, info) = self.owl()
        self.assertGreater(self.call(bg, 23), 0.0035)
        self.assertLess(self.call(bed, 23), 0.0003)
        self.assertEqual(holes, [])
        self.assertTrue(2.0 <= info["replaced"] <= 5.0, info)
        self.assertTrue(np.allclose(bed[0, 30 * SR:50 * SR], bg[0, 30 * SR:50 * SR], atol=1e-6))

    def test_a_voice_half_taken_for_the_animal_does_not_vouch_for_it(self):
        """MEASURED on Pulp Fiction: "Bird" 0.10 somewhere in the film's own sound, all of it people,
        let one of 0.24 stand. The film has to be as sure of it as we are."""
        _bg, (bed, _v, holes, _info) = self.owl(mistaken=0.12)
        self.assertLess(self.call(bed, 23), 0.0003)
        self.assertEqual(holes, [])

    def test_an_animal_of_the_films_own_stays(self):
        bg, (bed, _v, holes, info) = self.owl(pause=True)
        self.assertEqual((info["replaced"], holes), (0, []))
        self.assertTrue(np.allclose(bed[0, 20 * SR:50 * SR], bg[0, 20 * SR:50 * SR], atol=1e-6))
        for at in (23, 41):
            self.assertGreater(self.call(bed, at), 0.0035)

    def test_what_still_sounds_like_somebody_goes_silent(self):
        def always(mono, rate):
            m = nothing(mono, rate)
            if len(mono) == 54 * rate:                        # from the scene's own beginning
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

    def test_the_last_of_a_voice_goes_down_to_the_room(self):
        """MEASURED on Pulp Fiction: a moan's own pitch was left 22 dB under it, 25 dB over the
        room, and the listener, who knows no such body, called it an owl and a pigeon."""
        seconds, a, b = 60, 10 * SR, 50 * SR
        bg, v = room(seconds), talk(seconds)
        t = np.arange(bg.shape[1])
        bg[2] += 0.01 * np.sin(2 * np.pi * 2000.0 * t / SR)                    # the scene's own music
        x = bg + v
        bed, _v, holes, info = scenebed.make(x, SR, NAMES, (3 * SR, 57 * SR), Model(x, v, 0.04), nothing)
        self.assertLess(tone(bed, a, b), 0.0008)                               # 0.008 was left in
        self.assertEqual((holes, info["replaced"]), ([], 0))
        music = 2.0 / (b - a) * abs((bed[2, a:b] * np.exp(-2j * np.pi * 2000.0 * t[a:b] / SR)).sum())
        self.assertAlmostEqual(music, 0.01, delta=0.0005)
        for c in (0, 1, 3, 4, 5):                                              # nobody spoke there
            self.assertTrue(np.allclose(bed[c, a:b], bg[c, a:b], atol=1e-6), NAMES[c])

    def test_the_room_goes_on_where_a_voice_was(self):
        """No hole at its pitch either: that is brought down to the room, not taken out."""
        bg, v, n = room(30), talk(30), scenebed.GATE_N
        gate = lambda bed, voice: scenebed._gated(bg + v, bed, voice, (3 * SR, 27 * SR), [], SR)
        new = gate(bg + 0.04 * v, 0.96 * v)
        power = np.abs(np.fft.rfft(new[2, 5 * SR:5 * SR + 200 * n].reshape(-1, n) * np.hanning(n), axis=1)) ** 2
        at = int(round(TALK * n / SR))
        level = 10 * np.log10(power[:, at].mean() / power[:, at + 30:at + 60].mean())
        self.assertLess(abs(level), 7.0)                                       # it was 37
        self.assertTrue(np.array_equal(gate(0.1 * bg, v), 0.1 * bg))           # under the room: left alone

    def eaten(self, takes, tag=nothing, words=(), seconds=60, loud=0.003):
        """A model that takes that much of the room away with the voice."""
        bg, v = room(seconds, loud), talk(seconds)
        x = bg + v
        for a, b in words:
            x[:, int(a * SR):int(b * SR)] = 0
        whole = Model(x, v)

        def model(part, rate, pairs):
            left, voice = whole(part, rate, pairs)
            return left * (1.0 - takes), voice
        return bg, x, scenebed.make(x, SR, NAMES, (3 * SR, (seconds - 3) * SR), model, tag)

    def test_the_room_the_model_took_with_the_voice_is_put_back(self):
        """MEASURED on two real scenes: what was kept lay 12 dB under the film's own room."""
        bg, x, (bed, _v, holes, info) = self.eaten(0.9, words=[(20.0, 20.6)])
        a, b = 25 * SR, 50 * SR
        for c in range(6):
            level = 10 * np.log10((bed[c, a:b] ** 2).mean() / (bg[c, a:b] ** 2).mean())
            self.assertAlmostEqual(level, scenebed.ROOM_DB, delta=1.0)
            self.assertLess(abs(np.corrcoef(bed[c, a:b], bg[c, a:b])[0, 1]), 0.3)     # noise, not the film
        self.assertLess(tone(bed, a, b), 0.0005 * tone(x, a, b))                      # and no voice's pitch
        self.assertEqual(holes, [(20 * SR, int(20.6 * SR))])
        self.assertFalse(bed[:, 20 * SR:int(20.6 * SR)].any())
        self.assertFalse(bed[:, :3 * SR].any() or bed[:, 57 * SR:].any())

    def test_muted_words_are_neither_measured_nor_heard(self):
        inside = []

        def listen(mono, rate):                               # the scene is 3 to 57 s, heard from several places
            late = 54 * rate - len(mono)
            inside.append(abs(mono[int(17.05 * rate) - late:int(17.95 * rate) - late]).max())
            return nothing(mono, rate)
        words = [(5.0 + 1.5 * k, 6.0 + 1.5 * k) for k in range(33)]
        bg, _x, (bed, _v, _h, _i) = self.eaten(0.9, tag=listen, words=words)
        self.assertEqual(max(inside), 0.0)
        a, b = int(21.05 * SR), int(21.45 * SR)               # between two of them
        level = 10 * np.log10((bed[:, a:b] ** 2).mean() / (bg[:, a:b] ** 2).mean())
        self.assertAlmostEqual(level, scenebed.ROOM_DB, delta=1.5)

    def test_what_is_put_back_is_never_a_roar(self):
        _bg, _x, (bed, _v, _h, _i) = self.eaten(0.999, loud=0.05)
        self.assertAlmostEqual(10 * np.log10((bed[4, 10 * SR:50 * SR] ** 2).mean()), scenebed.ROOM_LOUDEST_DB, delta=1.0)

    def test_a_room_that_is_nearly_all_there_gets_no_hiss(self):
        bg, _x, (bed, _v, _h, _i) = self.eaten(0.25)
        a, b = 10 * SR, 50 * SR
        self.assertTrue(np.allclose(bed[4, a:b], 0.75 * bg[4, a:b], atol=1e-9))

    def test_room_that_is_taken_for_somebody_is_left_out_and_costs_no_silence(self):
        def breath(mono, rate):
            m = nothing(mono, rate)
            k = 20
            if np.sqrt((mono[k * rate:(k + 2) * rate] ** 2).mean()) > 0.0004:
                m[k, 41] = 0.5
            return m
        _bg, _x, (bed, _v, holes, _i) = self.eaten(0.9, tag=breath)
        level = lambda a, b: np.sqrt((bed[4, int(a * SR):int(b * SR)] ** 2).mean())
        self.assertEqual(holes, [])
        self.assertAlmostEqual(level(23.2, 24.8), 0.0003, delta=0.0001)
        self.assertGreater(level(30, 40), 0.0015)

    def test_a_leftover_that_is_heard_under_the_room_goes_and_the_room_stays(self):
        """MEASURED 2026-12-29 (Bad Thoughts, 795 s): "Chewing" 0.19 with the room put back, 0.27 with
        less of it, 0.01 in the room alone. The room was left out for it: a hole of 6 s, 20 dB deep."""
        def chewing(mono, rate):                              # heard only where there is a room round it
            m = nothing(mono, rate)
            for k in range(len(m)):
                two = mono[int(k * rate):int((k + 2) * rate)]
                if strength(two, 3000.0) > 0.00003 and np.sqrt((two ** 2).mean()) > 0.0004:
                    m[k, 54] = 0.3
            return m
        bg, v, a = room(60, 0.003), talk(60), int(23.6 * SR)
        bg[2, a:a + 9600] += 0.004 * np.sin(2 * np.pi * 3000.0 * np.arange(9600) / SR)
        whole = Model(bg + v, v)

        def model(part, rate, pairs):                         # takes the room for voice, and leaves the crumb
            left, voice = whole(part, rate, pairs)
            p = np.fft.rfft(left, axis=1)
            p[:, abs(np.fft.rfftfreq(left.shape[1], 1.0 / SR) - 3000.0) > 20.0] *= 0.05
            return np.fft.irfft(p, left.shape[1], axis=1), voice
        bed, _v, holes, _i = scenebed.make(bg + v, SR, NAMES, (3 * SR, 57 * SR), model, chewing)
        level = lambda c, p, q: np.sqrt((bed[c, int(p * SR):int(q * SR)] ** 2).mean())
        self.assertEqual(holes, [])
        self.assertGreater(strength(bg[2, a:a + 9600], 3000.0), 0.003)
        self.assertLess(strength(bed[2, a:a + 9600], 3000.0), 0.0005)
        for c in (2, 4):
            self.assertGreater(level(c, 23.0, 24.4), 0.0015)
        self.assertGreater(level(4, 30, 40), 0.0015)

    def test_somebody_heard_only_once_the_leftover_beside_is_gone_does_not_stay(self):
        """What a second listening hears for the first time is acted on like the rest."""
        bg, v, a, b = room(60, 0.003), talk(60), int(23.6 * SR), int(30.0 * SR)
        for at, hz in ((a, 3000.0), (b, 4000.0)):
            bg[2, at:at + 9600] += 0.004 * np.sin(2 * np.pi * hz * np.arange(9600) / SR)

        def masked(mono, rate):                               # the second is heard only without the first
            m, there = nothing(mono, rate), strength(mono[int(19.5 * rate):int(21.5 * rate)], 3000.0) > 0.00003
            for k in range(len(m)):
                two = mono[int(k * rate):int((k + 2) * rate)]
                if np.sqrt((two ** 2).mean()) > 0.0004 and strength(two, 3000.0 if there else 4000.0) > 0.00003:
                    m[k, 54] = 0.3
            return m
        whole = Model(bg + v, v)

        def model(part, rate, pairs):
            left, voice = whole(part, rate, pairs)
            p, f = np.fft.rfft(left, axis=1), np.fft.rfftfreq(left.shape[1], 1.0 / SR)
            p[:, (abs(f - 3000.0) > 20.0) & (abs(f - 4000.0) > 20.0)] *= 0.05
            return np.fft.irfft(p, left.shape[1], axis=1), voice
        bed, _v, _holes, _i = scenebed.make(bg + v, SR, NAMES, (3 * SR, 57 * SR), model, masked)
        full = [0, 1, 2, 4, 5]
        last = scenebed.attend(masked, bed[full, 3 * SR:57 * SR].mean(axis=0), SR)
        self.assertEqual([k / 4.0 + 3 for k in np.flatnonzero(last[:, 54] >= scenebed.HEARD)], [])

    def test_music_that_is_heard_as_somebody_with_the_room_stays_and_the_room_goes(self):
        def both(mono, rate):                                 # the music and the room together, never one alone
            m, two = nothing(mono, rate), mono[20 * rate:22 * rate]
            if strength(two, 500.0) > 0.002 and np.sqrt((np.diff(two, 2) ** 2).mean()) > 0.0005:
                m[20, 41] = 0.5
            return m
        bg, v = room(60, 0.003), talk(60)
        bg[0] += 0.02 * np.sin(2 * np.pi * 500.0 * np.arange(60 * SR) / SR)
        whole = Model(bg + v, v)

        def model(part, rate, pairs):
            left, voice = whole(part, rate, pairs)
            p = np.fft.rfft(left, axis=1)
            p[:, abs(np.fft.rfftfreq(left.shape[1], 1.0 / SR) - 500.0) > 20.0] *= 0.05
            return np.fft.irfft(p, left.shape[1], axis=1), voice
        bed, _v, holes, _i = scenebed.make(bg + v, SR, NAMES, (3 * SR, 57 * SR), model, both)
        self.assertEqual(holes, [])
        for t in (23.2, 24.0, 40.0):
            self.assertGreater(strength(bed[0, int(t * SR):int((t + 0.5) * SR)], 500.0), 0.018)
        self.assertLess(np.sqrt((bed[4, int(23.5 * SR):int(24.5 * SR)] ** 2).mean()), 0.0005)
        self.assertGreater(np.sqrt((bed[4, 40 * SR:41 * SR] ** 2).mean()), 0.0015)

    def test_a_scene_that_is_all_body_sound_is_all_hole(self):
        def everywhere(mono, rate):
            m = nothing(mono, rate)
            m[:, 45] = 0.9
            return m
        _bg, _x, _m, (bed, _v, holes, _i) = self.scene(seconds=12, at=(0, 12), tag=everywhere)
        self.assertEqual(holes, [(0, 12 * SR)])
        self.assertFalse(bed.any())


class LiftTests(unittest.TestCase):
    """A line taken out of a scene that plays, because it is said again: nothing else may change."""

    def lift(self, misses=0.0, tag=nothing, words=()):
        bg, v = room(12), talk(12)
        x = bg + v
        for a, b in words:
            x[:, int(a * SR):int(b * SR)] = 0
        at = (4 * SR, 7 * SR)
        return bg, x, at, scenebed.lift(x, SR, NAMES, at, Model(x, v, misses), tag)

    def test_the_voice_goes_and_the_room_is_the_films(self):
        bg, x, (lo, hi), (new, holes, info) = self.lift()
        self.assertEqual(holes, [])
        self.assertLess(tone(new, lo + SR // 4, hi - SR // 4), 0.001 * tone(x, lo, hi))
        self.assertGreater(np.corrcoef(new[0, lo + 1000:hi - 1000], bg[0, lo + 1000:hi - 1000])[0, 1], 0.98)
        self.assertFalse(new[:, :lo].any() or new[:, hi:].any())
        self.assertEqual(info["seconds"], 3.0)

    def test_it_turns_over_from_the_film_and_back_without_a_step(self):
        _bg, x, (lo, hi), (new, _h, _i) = self.lift()
        self.assertLess(np.abs(new[:, lo:lo + 4] - x[:, lo:lo + 4]).max(), 1e-3)
        self.assertLess(np.abs(new[:, hi - 4:hi] - x[:, hi - 4:hi]).max(), 1e-3)

    def test_the_muted_word_in_it_stays_a_hole(self):
        _bg, _x, _at, (new, holes, _i) = self.lift(words=[(5.0, 5.4)])
        self.assertEqual(holes, [(5 * SR, int(5.4 * SR))])
        self.assertFalse(new[:, 5 * SR:int(5.4 * SR)].any())

    def test_a_voice_that_is_still_there_refuses_it(self):
        with self.assertRaisesRegex(ValueError, "still heard"):
            self.lift(misses=0.5)

        def talks(mono, rate):
            m = nothing(mono, rate)
            m[1, 0] = 0.6
            return m
        with self.assertRaisesRegex(ValueError, "still heard"):
            self.lift(tag=talks)

    def test_one_that_is_only_heard_between_two_whole_seconds_refuses_it_too(self):
        def talks(mono, rate):                                # 5 s of sound: the line and a second either side
            m = nothing(mono, rate)
            if len(mono) == int(4.5 * rate):
                m[1, 0] = 0.6
            return m
        with self.assertRaisesRegex(ValueError, "still heard"):
            self.lift(tag=talks)


if __name__ == "__main__":
    unittest.main()
