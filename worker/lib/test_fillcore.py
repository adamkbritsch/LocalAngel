"""The numbers of a fill, held to the rule it was built for (decided 2026-12-27: filled in from
the sound round it, never from the time of the word)."""
import unittest

import numpy as np

import fillcore as fc

SR = 48000


def db(x):
    return 10 * np.log10(float(np.mean(np.asarray(x, dtype=np.float64) ** 2)) + 1e-20)


def noise(n, level_db, seed=0, lowpass=None):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(n)
    if lowpass:
        spec = np.fft.rfft(x)
        spec[int(lowpass * n / SR):] = 0
        x = np.fft.irfft(spec, n)
    return x / np.sqrt(np.mean(x ** 2)) * 10 ** (level_db / 20.0)


def scene(seconds=9.0, gap=(4.0, 5.0), room_db=-50.0, speech_db=-20.0, stolen_db=None, chans=1):
    """A window of film: a room, somebody talking in bursts, and one muted gap.
    Returns (mix, bg, voice, lo, hi, muted). `stolen_db`: how far under the room the model's
    "background" sits (it files a quiet room under the voice); None = it leaves the room whole."""
    n = int(seconds * SR)
    lo, hi = int(gap[0] * SR), int(gap[1] * SR)
    mix, bg, voice = [], [], []
    for c in range(chans):
        room = noise(n, room_db, seed=10 + c)
        talk = noise(n, speech_db, seed=20 + c, lowpass=3000)
        t = np.arange(n) / float(SR)
        talk *= ((t % 0.6) < 0.35)                     # 0.35 s of talk, 0.25 s of pause
        left = room if stolen_db is None else room * 10 ** (stolen_db / 20.0)
        m, b, v = room + talk, left.copy(), (room + talk) - left
        for a in (m, b, v):
            a[lo:hi] = 0.0
        mix.append(m), bg.append(b), voice.append(v)
    return np.array(mix), np.array(bg), np.array(voice), lo, hi, [(lo, hi)]


class FramesTests(unittest.TestCase):
    def test_frames_lie_wholly_outside_every_muted_span(self):
        muted = [(100000, 120000), (150000, 160000)]
        for side, edge in ((-1, 150000), (+1, 120000), (-1, 100000), (+1, 160000)):
            got = fc.valid_starts(side, edge, muted, 400000)
            self.assertTrue(got)
            for s in got:
                self.assertFalse(any(s < hi and s + fc.N > lo for lo, hi in muted), (side, edge, s))

    def test_the_nearest_frames_come_first_and_none_is_past_the_reach(self):
        got = fc.valid_starts(-1, 200000, [(200000, 240000)], 480000, want=5)
        self.assertEqual(got, [200000 - fc.N - k * fc.H for k in range(5)])
        got = fc.valid_starts(+1, 240000, [(200000, 240000)], 480000, want=3)
        self.assertEqual(got, [240000 + k * fc.H for k in range(3)])
        self.assertEqual(fc.valid_starts(-1, 4000, [(4000, 9000)], 480000), [])    # no room before
        far = fc.valid_starts(+1, 0, [], 10 * SR, want=10 ** 6, reach=SR)
        self.assertTrue(all(s + fc.N <= SR for s in far))

    def test_a_film_that_ends_in_the_gap_has_frames_on_one_side_only(self):
        self.assertEqual(fc.valid_starts(+1, 90000, [(80000, 90000)], 90000), [])


class FillTests(unittest.TestCase):
    def test_nothing_inside_a_muted_span_is_ever_read(self):
        """THE RULE. What is in a muted span is poisoned here; a fill that read one sample
        of it would not be a number any more."""
        mix, bg, voice, lo, hi, muted = scene(seconds=14.0, gap=(6.0, 7.0), chans=2)
        other = (int(3.0 * SR), int(3.6 * SR))          # another muted word in the window
        muted = [other, (lo, hi)]
        for a in (mix, bg, voice):
            a[:, other[0]:other[1]] = 0.0
        clean, parts = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 7)
        for a in (mix, bg, voice):
            a[:, lo:hi] = np.nan
            a[:, other[0]:other[1]] = np.nan
        poisoned, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 7)
        self.assertTrue(np.isfinite(poisoned).all())
        self.assertTrue(np.array_equal(clean, poisoned))

    def test_the_fill_is_as_loud_as_the_room_a_little_under(self):
        mix, bg, voice, lo, hi, muted = scene()
        fill, parts = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1)
        self.assertEqual(fill.shape, (1, hi - lo))
        mid = fill[0, SR // 10:-SR // 10]
        self.assertAlmostEqual(db(mid), -50.0 + fc.TRIM_DB, delta=2.0)
        self.assertEqual(parts["model_frames"], [fc.REF_FRAMES, fc.REF_FRAMES])

    def test_a_room_the_model_filed_under_the_voice_is_heard_in_the_pauses(self):
        """MEASURED 2026-12-28 (Drive, w010): the model's background of a quiet two-hander
        sat 20 dB under the room between the words, and the fill was a hole."""
        mix, bg, voice, lo, hi, muted = scene(stolen_db=-20.0)
        fill, parts = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1)
        self.assertGreaterEqual(min(parts["pause_frames"]), fc.PAUSE_MIN_FRAMES)
        self.assertAlmostEqual(db(fill[0, SR // 10:-SR // 10]), -50.0 + fc.TRIM_DB, delta=3.0)
        # and it is the ROOM that is heard there, not the voice: nowhere near the talk's level
        self.assertLess(db(fill), -40.0)

    def test_talk_with_no_pause_goes_by_what_the_model_leaves(self):
        n = 9 * SR
        lo, hi = 4 * SR, 5 * SR
        room, talk = noise(n, -50.0, 1), noise(n, -20.0, 2)       # somebody never stops
        mix, bg, voice = (room + talk)[None], room[None].copy(), talk[None].copy()
        for a in (mix, bg, voice):
            a[:, lo:hi] = 0.0
        fill, parts = fc.fill_gap(mix, bg, voice, lo, hi, [(lo, hi)], SR, 1)
        self.assertEqual(parts["pause_frames"], [0, 0])
        self.assertAlmostEqual(db(fill[0, SR // 10:-SR // 10]), -50.0 + fc.TRIM_DB, delta=2.0)

    def test_the_films_own_room_is_the_least_a_fill_has(self):
        """Talk without a pause, and a model that took the room for voice: the room is then what
        the film gets down to near by, a pitch at a time. Where the fill has more, it stays."""
        mix, bg, voice, lo, hi, muted = scene(stolen_db=-30.0, chans=2)
        voice[:] = noise(voice.shape[1], -20.0, 8)                # it never stops
        level = lambda db_: np.full(fc.N // 2 + 1, 10 ** (db_ / 10.0) * fc.WSUM)
        room = np.array([[level(-50.0), level(-90.0)]] * 2)
        bare, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1)
        fill, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1, room=room)
        self.assertLess(db(bare[0]), -75.0)
        self.assertAlmostEqual(db(fill[0, SR // 10:-SR // 10]), -50.0 + fc.TRIM_DB, delta=1.0)
        self.assertAlmostEqual(db(fill[1]), db(bare[1]), delta=0.5)

    def test_a_side_with_pauses_goes_by_them_and_not_by_the_room(self):
        mix, bg, voice, lo, hi, muted = scene()
        loud = np.full((2, 1, fc.N // 2 + 1), 10 ** (-20.0 / 10.0) * fc.WSUM)
        bare, parts = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1)
        fill, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1, room=loud)
        self.assertGreaterEqual(min(parts["pause_frames"]), fc.PAUSE_MIN_FRAMES)
        self.assertTrue(np.array_equal(bare, fill))
        voice[:, hi:] = noise(voice.shape[1] - hi, -20.0, 8)      # after it, nobody pauses
        fill, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1, room=loud)
        self.assertAlmostEqual(db(fill[0, SR // 20:SR // 10]), -50.0, delta=5.0)
        self.assertGreater(db(fill[0, -SR // 8:-SR // 20]), -26.0)

    def test_the_fill_has_the_colour_of_the_sound_beside_it(self):
        n = 9 * SR
        lo, hi = 4 * SR, 5 * SR
        rumble = noise(n, -40.0, 3, lowpass=400)
        mix = rumble[None].copy()
        mix[:, lo:hi] = 0.0
        fill, _ = fc.fill_gap(mix, mix.copy(), np.zeros_like(mix), lo, hi, [(lo, hi)], SR, 1)
        spec = np.abs(np.fft.rfft(fill[0])) ** 2
        cut = int(600 * (hi - lo) / SR)
        self.assertGreater(spec[:cut].sum() / spec[cut:].sum(), 1000.0)

    def test_it_turns_from_the_sound_before_into_the_sound_after(self):
        n = 10 * SR
        lo, hi = 4 * SR, 6 * SR
        x = np.concatenate([noise(lo, -30.0, 4), np.zeros(hi - lo), noise(n - hi, -50.0, 5)])[None]
        fill, _ = fc.fill_gap(x, x.copy(), np.zeros_like(x), lo, hi, [(lo, hi)], SR, 1)
        q = (hi - lo) // 4
        self.assertAlmostEqual(db(fill[0, SR // 20:q]), -30.0 + fc.TRIM_DB, delta=3.0)
        self.assertAlmostEqual(db(fill[0, -q:-SR // 20]), -50.0 + fc.TRIM_DB, delta=3.0)

    def test_it_begins_and_ends_at_nothing(self):
        mix, bg, voice, lo, hi, muted = scene(room_db=-30.0)
        fill, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1)
        self.assertLess(abs(fill[0, 0]), 1e-3 * np.abs(fill).max() + 1e-12)
        self.assertLess(abs(fill[0, -1]), 1e-3 * np.abs(fill).max() + 1e-12)

    def test_one_side_is_enough_and_neither_is_none(self):
        n = 6 * SR
        x = noise(n, -40.0, 6)[None]
        lo, hi = n - SR, n                                       # the film ends in the gap
        x[:, lo:hi] = 0.0
        fill, parts = fc.fill_gap(x, x.copy(), np.zeros_like(x), lo, hi, [(lo, hi)], SR, 1)
        self.assertEqual(parts["model_frames"][1], 0)
        self.assertAlmostEqual(db(fill[0, SR // 10:-SR // 10]), -40.0 + fc.TRIM_DB, delta=2.0)
        tiny = np.zeros((1, 3000))
        self.assertEqual(fc.fill_gap(tiny, tiny, tiny, 1000, 2000, [(1000, 2000)], SR, 1)[0], None)

    def test_the_same_gap_is_filled_with_the_same_samples(self):
        mix, bg, voice, lo, hi, muted = scene()
        a, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 5, key=123456)
        b, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 5, key=123456)
        c, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 6, key=123456)
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))

    def test_a_silent_speaker_stays_silent(self):
        mix, bg, voice, lo, hi, muted = scene(chans=2)
        mix[1] = 0.0
        bg[1] = 0.0
        fill, _ = fc.fill_gap(mix, bg, voice, lo, hi, muted, SR, 1)
        self.assertLess(db(fill[1]), -120.0)
        self.assertGreater(db(fill[0]), -60.0)


class SilentRunTests(unittest.TestCase):
    def frames(self, n=20000, zero=(8000, 12000)):
        x = np.ones((n, 2), dtype=np.float32)
        x[zero[0]:zero[1]] = 0.0
        return x

    def test_the_fill_goes_where_the_sound_is_really_off(self):
        # the mute was switched 37 samples late and 203 early of where it was asked for
        x = self.frames(zero=(8037, 11797))
        self.assertEqual(fc.silent_run(x, 8000, 12000, 960), (8037, 11797))

    def test_never_further_than_the_slack_from_the_plan(self):
        x = self.frames(zero=(2000, 18000))                      # the film itself is silent here
        self.assertEqual(fc.silent_run(x, 8000, 12000, 960), (7040, 12960))

    def test_a_gap_that_is_not_silent_is_no_gap(self):
        self.assertIsNone(fc.silent_run(np.ones((20000, 2), dtype=np.float32), 8000, 12000, 960))

    def test_one_speaker_playing_is_not_silence(self):
        x = self.frames()
        x[9000:9010, 1] = 0.5
        a, b = fc.silent_run(x, 8000, 12000, 960)
        self.assertEqual((a, b), (9010, 12000))                   # round the middle, and only that


class ClusterTests(unittest.TestCase):
    def test_words_near_each_other_are_separated_once(self):
        gaps = [(100000, 110000), (300000, 310000), (5000000, 5010000)]
        got = fc.clusters(gaps, 4 * SR, 10 ** 7, 60 * SR)
        self.assertEqual([(lo, hi, len(g)) for lo, hi, g in got],
                         [(0, 310000 + 4 * SR, 2), (5000000 - 4 * SR, 5010000 + 4 * SR, 1)])

    def test_a_window_stops_growing(self):
        gaps = [(k * 5 * SR, k * 5 * SR + SR) for k in range(1, 40)]
        got = fc.clusters(gaps, 4 * SR, 10 ** 9, 30 * SR)
        self.assertGreater(len(got), 4)
        self.assertTrue(all(hi - lo <= 30 * SR for lo, hi, _g in got))
        self.assertEqual(sum(len(g) for _lo, _hi, g in got), 39)


class PairingTests(unittest.TestCase):
    def test_how_the_speakers_go_through_a_two_channel_model(self):
        self.assertEqual(fc.pairing(["FL", "FR", "FC", "LFE", "BL", "BR"]),
                         ([(0, 1), (4, 5), (2, 2)], [3], [0, 1, 2]))
        self.assertEqual(fc.pairing(["FL", "FR", "FC", "LFE", "SL", "SR"]),
                         ([(0, 1), (4, 5), (2, 2)], [3], [0, 1, 2]))
        self.assertEqual(fc.pairing(["FL", "FR"]), ([(0, 1)], [], [0, 1]))
        self.assertEqual(fc.pairing(["FC"]), ([(0, 0)], [], [0]))
        pairs, alone, front = fc.pairing(["FL", "FR", "LFE", "BC"])
        self.assertEqual((pairs, alone, front), ([(0, 1), (3, 3)], [2], [0, 1]))


if __name__ == "__main__":
    unittest.main()
