"""Who is speaking (voiceprint.py)."""
import unittest

import numpy as np

import voiceprint


def person(seed, n, spread=.55, dim=64):
    """`n` prints of one made-up voice: a direction of its own with something of the moment in
    each, as far from one another as a real person's lines are."""
    r = np.random.RandomState(seed)
    base = r.randn(dim)
    x = base / np.linalg.norm(base) + spread * r.randn(n, dim) / np.sqrt(dim) * 1.6
    return x / np.linalg.norm(x, axis=1, keepdims=True)


class FbankTests(unittest.TestCase):
    def test_it_is_the_picture_the_model_was_taught_on(self):
        # Reference: torchaudio 2.x compliance.kaldi.fbank (80 bins, hamming, no dither) on the
        # same samples, mean taken off.
        r, n = np.random.RandomState(5), 16000
        x = (.3 * np.sin(2 * np.pi * 220 * np.arange(n) / 16000) + .05 * r.randn(n)).astype(np.float32)
        got = voiceprint.fbank(x)
        self.assertEqual(got.shape, (98, 80))
        want = [[1.4247, .0007, -1.2113, .3217, -.1793], [1.4812, .028, .2401, .4809, -.1662],
                [.7979, .0326, .7989, .9271, .08]]
        np.testing.assert_allclose(got[[0, 40, 97]][:, [0, 7, 30, 55, 79]], want, atol=2e-3)

    def test_a_sound_shorter_than_one_frame_is_no_picture(self):
        self.assertEqual(voiceprint.fbank(np.zeros(100)).shape, (0, 80))


class GroupTests(unittest.TestCase):
    def test_each_voice_is_one_group(self):
        E = np.concatenate([person(1, 30), person(2, 12), person(3, 5)])
        got = voiceprint.group(E, np.ones(len(E)))
        self.assertEqual([len(set(got[a:b])) for a, b in ((0, 30), (30, 42), (42, 47))], [1, 1, 1])
        self.assertEqual(len(set(got)), 3)

    def test_nobody_is_nobody(self):
        self.assertEqual(list(voiceprint.group(np.zeros((0, 8)), [])), [])
        self.assertEqual(len(voiceprint.group(person(1, 1), [1.0])), 1)


class CastTests(unittest.TestCase):
    def setUp(self):
        self.E = np.concatenate([person(1, 30), person(2, 12), person(3, 7)])
        self.talk = [{"a": 10.0 * i, "b": 10.0 * i + 2.0, "text": "x"} for i in range(49)]
        self.cast = voiceprint.Cast(self.talk, self.E)

    def test_a_line_is_given_to_the_voice_it_sounds_like(self):
        for seed, i in ((1, 3), (2, 35)):
            who, score, margin = self.cast.whose(person(seed, 40)[i % 40], 300.0, 302.0)
            self.assertIn(i, self.cast.members[who])
            self.assertGreater(score, .4)
            self.assertGreater(margin, .1)

    def test_a_voice_the_film_has_nowhere_near_is_not_the_answer(self):
        # The third voice only ever speaks at 420 to 482 s.
        far = self.cast.whose(person(3, 9)[8], 10.0, 12.0, reach=60.0)
        self.assertTrue(far is None or 43 not in self.cast.members[far[0]])
        self.assertIn(43, self.cast.members[self.cast.whose(person(3, 9)[8], 425.0, 427.0, reach=60.0)[0]])

    def test_an_unclear_line_goes_to_somebody_in_the_scene_and_not_in_the_one_before(self):
        # MEASURED on Pulp Fiction's motel room (42 labelled lines): by the whole film's voices 39
        # were right, by those heard within a minute of the line all 42.
        A, C = self.cast.centre[self.cast.of[0]], self.cast.centre[self.cast.of[43]]
        v = .5 * A + .56 * C
        v = v / np.linalg.norm(v)
        self.assertGreater(float(C @ v), float(A @ v))
        self.assertEqual(self.cast.whose(v, 200.0, 202.0)[0], self.cast.of[0])      # A's scene
        self.assertEqual(self.cast.whose(v, 445.0, 447.0)[0], self.cast.of[43])     # C's

    def test_somebody_who_is_not_in_the_scene_has_to_sound_like_it(self):
        """MEASURED on Pulp Fiction's motel room: a "No." of the woman's was .26 a catch-all voice's of
        no scene, .21 hers and .18 the man's."""
        voices = np.array([self.cast.centre[self.cast.of[i]] for i in (0, 35, 43)])
        for much, who in ((.36, 0), (.6, 43)):       # .1 off for being away: under LIKE, and over it
            v = np.linalg.lstsq(voices, np.array([.2, 0.0, much]), rcond=None)[0]     # so alike to each
            v = v + np.linalg.svd(voices)[2][-1] * np.sqrt(1.0 - float(v @ v))        # and to nobody else
            self.assertEqual(self.cast.whose(v, 200.0, 202.0)[0], self.cast.of[who], much)

    def test_a_way_of_speaking_is_nobody(self):
        """MEASURED on Pulp Fiction: one group of 141 s was in 40 stretches of the film with 3.5 s in
        each, the whispers and the shouts of everybody. Its people say 5.6 s or more where they talk."""
        talk, rows = [], []
        A, B, W = person(1, 60), person(2, 60), person(4, 12)
        for scene in range(12):
            for i in range(10):                                # A and B turn about, 2 s each
                talk.append({"a": 200.0 * scene + 4 * i, "b": 200.0 * scene + 4 * i + 2, "text": "x"})
                rows.append((A if i % 2 else B)[5 * scene + i // 2])
            talk.append({"a": 200.0 * scene + 50, "b": 200.0 * scene + 52, "text": "hush"})
            rows.append(W[scene])                              # and one of them whispers
        cast = voiceprint.Cast(talk, np.array(rows))
        self.assertEqual(sorted(len(m) for m in cast.members.values() if len(m) > 20), [60, 60])
        self.assertEqual(len(cast.centre), 2)

    def test_a_line_that_sounds_like_nobody_there_is_nobodys(self):
        v = np.linalg.svd(np.array(list(self.cast.centre.values())))[2][-1]
        self.assertIsNone(self.cast.whose(v, 200.0, 201.0))

    def test_a_line_does_not_answer_for_itself(self):
        # Its own sound is in the film's talk too: it is not held against itself.
        i = 35
        a, b = self.talk[i]["a"], self.talk[i]["b"]
        without = voiceprint.Cast(self.talk[:i] + self.talk[i + 1:], np.delete(self.E, i, axis=0))
        self.assertAlmostEqual(self.cast.whose(self.E[i], a, b)[1], without.whose(self.E[i], a, b)[1], places=1)

    def test_no_voice_at_all_is_no_answer(self):
        self.assertIsNone(voiceprint.Cast([], np.zeros((0, 64))).whose(person(1, 1)[0], 0.0, 1.0))

    def test_a_short_line_is_put_with_a_voice_and_does_not_make_one(self):
        talk = self.talk + [{"a": 500.0, "b": 500.6, "text": "Yes."}]
        cast = voiceprint.Cast(talk, np.concatenate([self.E, person(1, 40)[39:]]))
        self.assertIn(49, cast.members[cast.of[0]])
        self.assertEqual(len(cast.members), len(self.cast.members))

    def test_a_line_or_two_that_sound_like_nobody_are_nobodys(self):
        # MEASURED on Pulp Fiction: 285 groups, of which 19 say 12 s or more and are its people.
        # The rest are one shouted or whispered line each, and answered for a character's own.
        talk = self.talk + [{"a": 500.0, "b": 502.0, "text": "?"}, {"a": 510.0, "b": 512.0, "text": "!"}]
        cast = voiceprint.Cast(talk, np.concatenate([self.E, person(9, 2)]))
        self.assertEqual(len(cast.members), 3)
        self.assertEqual(cast.of[49:], [None, None])

    def test_two_people_taken_for_one_voice_are_told_apart_by_where_they_speak(self):
        """Two men of one film were one voice (their means .62 alike), and one said his lines with the other's."""
        one, two = np.array([1.0, 0, 0]), np.array([.62, .7846, 0])
        talk = [{"a": 10.0 * i, "b": 10.0 * i + 2.0, "text": "x"} for i in range(80)]
        cast = voiceprint.Cast(talk, np.array([one] * 50 + [two] * 30))
        self.assertEqual(len(cast.members), 1)
        self.assertGreater(float(cast.near(0, 700.0, 710.0) @ two), .99)
        self.assertGreater(float(cast.near(0, 100.0, 110.0) @ one), .99)
        self.assertLess(cast.alike([3, 4], cast.near(0, 700.0, 710.0)), .65)
        self.assertGreater(cast.alike([70], cast.near(0, 700.0, 710.0)), .99)

    def test_who_hardly_speaks_there_sounds_as_in_the_whole_film(self):
        talk = [{"a": 10.0 * i, "b": 10.0 * i + 2.0, "text": "x"} for i in range(20)]
        cast = voiceprint.Cast(talk, np.array([[1.0, 0]] * 20))
        np.testing.assert_allclose(cast.near(0, 5000.0, 5002.0), cast.centre[0])

    def test_a_film_that_hardly_speaks_has_the_voices_it_has(self):
        cast = voiceprint.Cast(self.talk[:2], self.E[:2])
        self.assertEqual(len(cast.members), 1)


class SureTests(unittest.TestCase):
    def test_a_guess_is_not_an_answer(self):
        self.assertTrue(voiceprint.sure((0, voiceprint.SURE_LIKE, voiceprint.SURE_BY)))
        self.assertFalse(voiceprint.sure((0, voiceprint.SURE_LIKE - .01, .5)))
        self.assertFalse(voiceprint.sure((0, .9, voiceprint.SURE_BY - .01)))
        self.assertFalse(voiceprint.sure(None))


if __name__ == "__main__":
    unittest.main()
