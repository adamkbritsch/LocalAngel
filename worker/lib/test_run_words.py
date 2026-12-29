"""The clean words the voice worker says in the mutes (run_voice.py's "sentences"), with stand-ins
for its models: every word is a tone of its own half a second long, so what is "heard" in a sound
is read off the sound and nothing else."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np

import run_voice as rv

FILM, OUT = rv.FILM_RATE, rv.RATE
WORDS = "put out the flipping cigarette im eating we pay for this fudging piece of shrimp now fucking".split()
PITCH = dict((w, 300 + 40 * i) for i, w in enumerate(WORDS))
LINE = "Put out the flipping cigarette, I'm eating."


def tone(word, seconds, rate=FILM, loud=.1):
    t = np.arange(int(round(seconds * rate))) / float(rate)
    return (loud * np.sin(2 * np.pi * PITCH[word] * t)).astype(np.float32)


class Kit(object):
    def __init__(self):
        self.filled, self.instead, self.heard_calls, self.listened = [], {}, 0, []

    def prints(self, sounds):
        return [None if not len(x) or np.abs(x).max() < 1e-4 else np.eye(4)[0] for x in sounds]

    def lift(self, x):
        return x

    def talks(self, x):
        return not self.words_in(np.asarray(x), 16000) == ["now"]          # the film's noise

    @staticmethod
    def words_in(x, rate):
        out, n = [], int(.05 * rate)
        for i in range(0, len(x) - n + 1, n):
            y = x[i:i + n]
            if np.abs(y).max() < .003:
                w = None
            else:
                f = np.abs(np.fft.rfft(y * np.hanning(n), 4 * rate)).argmax() / 4.0
                w = min(PITCH, key=lambda k: abs(PITCH[k] - f))
            out.append(w)
        return [w for i, w in enumerate(out) if w and (i == 0 or out[i - 1] != w)]

    def hear(self, sounds):
        self.heard_calls += 1
        self.listened += [np.asarray(x).copy() for x in sounds]
        return [" ".join(self.words_in(np.asarray(x), 16000)) for x in sounds]

    def fill(self, x, gaps, text, seeds):
        self.filled.append((x.copy(), list(gaps), text, tuple(seeds)))
        have, groups, on = self.words_in(x, FILM), [[]], False
        for w in rv.spelling.words(text):
            if have and w == have[0]:
                have.pop(0)
                if groups[-1]:
                    groups.append([])
            else:
                groups[-1].append(w)
        out = []
        for seed in seeds:
            y = 2.0 * x                                       # the vocoder's own level
            for (lo, hi), ws in zip(gaps, groups):
                ws = [self.instead.get((w, seed), self.instead.get(w, w)) for w in ws]
                y[lo:hi] = np.resize(np.concatenate([tone(w, (hi - lo) / FILM / len(ws), loud=.2)
                                                     for w in ws]), hi - lo)
            out.append(y)
        return np.stack(out)


class WordsTests(unittest.TestCase):
    told = None                                     # the mutes the worker is told, if not the film's

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.film = np.zeros(40 * FILM, np.float32)
        self.say(10.0, "put out the fucking cigarette im eating")
        self.never = [[11.5, 12.0]]
        self.kit = Kit()
        self.asked = [{"id": "w0001", "a": 9.8, "b": 13.8, "line": LINE, "gaps": [self.gap("w0001a", 11.5, 12.0, "flipping")]}]

    def say(self, at, text):
        for i, w in enumerate(text.split()):
            lo = int((at + .5 * i) * FILM)
            self.film[lo:lo + FILM // 2] = tone(w, .5)

    @staticmethod
    def gap(name, a, b, word):
        return {"id": name, "lo": int(a * OUT), "hi": int(b * OUT), "word": word}

    def run_it(self, **k):
        film = self.film.copy()
        for a, b in self.never:
            film[int(a * FILM):int(b * FILM)] = 0
        path = os.path.join(self.d, "film.s16")
        (film * 32767).astype("<i2").tofile(path)
        self.spec = {"schema": 1, "key": "k", "film": path, "film_rate": FILM, "rate": OUT, "lines": [],
                     "sentences": self.asked, "never": self.told or self.never, "avoid": [], "talk": [],
                     "sound": os.path.join(self.d, "voices.f32"), "out": os.path.join(self.d, "said.json")}
        return rv.run(self.spec, self.kit, **k)["lines"]

    def test_the_clean_word_fills_its_mute_exactly(self):
        got, = self.run_it()
        self.assertEqual((got["id"], got["ok"], got["why"]), ("w0001a", True, ""))
        self.assertEqual((got["lo"], got["hi"]), (int(11.5 * OUT), 12 * OUT))
        self.assertEqual((got["info"]["said"], got["info"]["heard"]), ("flipping", "flipping"))
        x = np.fromfile(self.spec["sound"], "<f4")
        self.assertEqual((got["offset"], len(x)), (0, OUT // 2))
        self.assertEqual(Kit.words_in(x, OUT), ["flipping"])
        self.assertAlmostEqual(float(np.abs(x).max()), .1, delta=.005)      # as loud as the line round it

    def test_the_whole_sentence_is_what_the_model_is_given_and_nothing_of_the_mute(self):
        self.run_it()
        x, gaps, text, _seeds = self.kit.filled[0]
        self.assertEqual(text, LINE)
        self.assertEqual(gaps, [(int(round(1.7 * FILM)), int(round(2.2 * FILM)))])
        self.assertEqual(float(np.abs(x[gaps[0][0]:gaps[0][1]]).max()), 0.0)
        for heard in self.kit.listened:
            self.assertNotIn("fucking", Kit.words_in(heard, 16000))

    def test_a_mute_is_silent_to_the_sample_for_every_model(self):
        """ffmpeg switches a mute on in steps of 5 ms (channels.REGROUP), so the engine's copy of
        the film can have that much of a word's start in it (measured 2026-12-29)."""
        real, lifted, begin = self.kit.lift, [], int(11.5 * FILM)
        self.kit.lift = lambda x: (lifted.append(x.copy()), real(x))[1]
        self.never = [[11.506, 12.0]]                       # what the engine's gate left
        with mock.patch.object(self, "told", [[11.5, 12.0]]):
            self.run_it()
        at = begin - int(9.8 * FILM)
        self.assertEqual(float(np.abs(lifted[0][at:at + FILM // 2]).max()), 0.0)
        self.assertGreater(float(np.abs(lifted[0][at - 200:at]).max()), 0.0)

    def test_what_the_mute_took_of_the_sentence_is_said_with_it(self):
        self.never = [[11.0, 12.5]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.0, 12.5, "flipping")]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "the flipping cigarette,"))

    def test_the_place_of_the_whole_sentence_is_told(self):
        got, = self.run_it()
        a, b = got["info"]["around"]
        self.assertAlmostEqual(a / OUT, 10.0, delta=.15)
        self.assertAlmostEqual(b / OUT, 13.5, delta=.15)

    def test_a_take_that_does_not_say_it_is_made_again(self):
        for seed in range(rv.TAKES_OF_A_WORD[0]):
            self.kit.instead[("flipping", seed)] = "fucking"
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["round"]), (True, 1))

    def test_a_word_that_never_comes_out_is_not_said_and_says_why(self):
        self.kit.instead["flipping"] = "fucking"
        got, = self.run_it()
        self.assertEqual((got["ok"], got["offset"], got["why"]), (False, None, "other words are heard in it"))
        self.assertEqual(os.path.getsize(self.spec["sound"]), 0)
        self.assertEqual(len(self.kit.filled), rv.ROUNDS)

    def test_two_mutes_of_one_sentence_are_filled_together_and_stand_alone(self):
        self.say(20.0, "we pay for this fucking piece of fucking now")
        self.never += [[22.0, 22.5], [23.5, 24.0]]
        self.asked = [{"id": "w0002", "a": 19.8, "b": 24.8, "line": "We pay for this fudging piece of shrimp now",
                       "gaps": [self.gap("w0002a", 22.0, 22.5, "fudging"), self.gap("w0002b", 23.5, 24.0, "shrimp")]}]
        self.kit.instead["shrimp"] = "fucking"
        one, two = self.run_it()
        self.assertEqual((one["ok"], two["ok"]), (True, False))
        self.assertEqual(one["info"]["heard"], "fudging")

    def test_nobody_beside_it_is_no_voice_to_learn(self):
        self.film[:] = 0
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, rv.NOBODY_NEAR))
        self.assertEqual(self.kit.filled, [])

    def test_a_noise_the_listener_makes_words_of_is_nobody(self):
        """Music and screams are written down as "Thank you." and "you" (live-caught 2026-12-29)."""
        self.film[:] = 0
        self.say(10.0, "now now now fucking now now now")
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, rv.NOBODY_NEAR))

    def test_all_of_the_sentence_is_asked_for_and_in_the_end_as_much_as_there_is_time_for(self):
        """A model that is not told a word hears that it is missing and makes one up (2026-12-29)."""
        self.film[int(10.5 * FILM):int(11.5 * FILM)] = 0         # "out the" is not heard
        self.kit.instead["flipping"] = "fucking"
        self.run_it()
        self.assertEqual([t for _x, _g, t, _s in self.kit.filled], [LINE, LINE, "Put flipping cigarette, I'm eating."])

    def test_one_take_is_listened_to_before_more_are_made(self):
        self.run_it()
        self.assertEqual([len(s) for _x, _g, _t, s in self.kit.filled], [1])

    def test_a_word_that_does_not_come_out_leaves_what_was_heard(self):
        self.kit.instead["flipping"] = "fucking"
        got, = self.run_it()
        self.assertIn("put out the fucking cigarette im eating", got["info"]["tried"])

    def test_a_take_is_not_refused_for_the_films_own_words_beside_it(self):
        """What the subtitles leave out beside a mute looked like words too many in the take: the mute
        alone is heard before it is refused (Drive, 1:15:00: "Oh, golly." and then "Listen to me")."""
        self.asked[0]["line"] = "Put out the flipping."
        self.kit.hear, real = (lambda sounds: [t.replace("cigarette im eating", "cigarette", 1) if len(t.split()) < 4 else t
                                               for t in real(sounds)]), self.kit.hear
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["heard"], got["info"]["alone"]), (True, "flipping", True))
        self.kit.instead["flipping"] = "fucking"
        self.setUp()
        self.kit.instead["flipping"] = "fucking"
        self.asked[0]["line"] = "Put out the flipping."
        self.assertFalse(self.run_it()[0]["ok"])

    def unlike(self, times):
        """The first `times` words said are in somebody else's voice."""
        left, short = [times], int(.6 * 16000)

        def prints(sounds):
            out = []
            for x in sounds:
                other = len(x) <= short and left[0] > 0
                left[0] -= other
                out.append(np.eye(4)[1 if other else 0])
            return out
        self.kit.prints = prints

    def test_a_word_in_another_voice_is_said_again_and_the_likest_is_kept(self):
        """user, 2026-12-28, of who says it: "in that character's voice"."""
        self.unlike(1)
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["round"], got["info"]["like"]), (True, 1, 1.0))

    def test_a_word_like_nobody_is_still_that_word(self):
        """Half a second in a noise has no voice to tell: the words are the proof, the likeness ranks."""
        self.unlike(99)
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["round"], got["info"]["like"]), (True, 0, 0.0))
        self.assertEqual(len(self.kit.filled), 2)       # the last round says less of the sentence

    def test_what_is_said_in_the_mute_is_written_down_and_not_what_was_asked_for(self):
        """A neighbour the film says itself is not in the mute (docs/NEW-AUDIO.md: the text said)."""
        real = self.kit.hear
        self.kit.hear = lambda sounds: [{"put out the": "put out"}.get(t, t.replace("the flipping", "a flipping"))
                                        for t in real(sounds)]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], got["info"]["heard"]), (True, "flipping", "flipping"))

    def test_more_than_the_mute_has_room_for(self):
        self.asked[0]["gaps"][0]["word"] = "company in a pancake house and then some more of it"
        self.asked[0]["line"] = ""
        self.assertEqual([(g["ok"], g["why"]) for g in self.run_it()], [(False, rv.NO_ROOM)])

    def test_a_sentence_that_breaks_the_model_costs_itself(self):
        real = self.kit.fill
        self.say(20.0, "put out the fucking cigarette im eating")
        self.never.append([21.5, 22.0])
        self.asked.append({"id": "w0002", "a": 19.8, "b": 23.8, "line": LINE.replace("flipping", "fudging"),
                           "gaps": [self.gap("w0002a", 21.5, 22.0, "fudging")]})

        def breaks(x, gaps, text, seeds):
            if "flipping" in text:
                raise ValueError("no")
            return real(x, gaps, text, seeds)
        self.kit.fill = breaks
        got = self.run_it()
        self.assertEqual([(g["id"], g["ok"]) for g in got], [("w0001a", False), ("w0002a", True)])
        self.assertIn("could not be made", got[0]["why"])

    def test_a_run_that_was_stopped_goes_on_from_there(self):
        self.say(20.0, "put out the fucking cigarette im eating")
        self.never.append([21.5, 22.0])
        self.asked.append({"id": "w0002", "a": 19.8, "b": 23.8, "line": LINE,
                           "gaps": [self.gap("w0002a", 21.5, 22.0, "flipping")]})
        self.run_it()
        first = np.fromfile(self.spec["sound"], "<f4")
        with open(self.spec["out"]) as f:
            doc = json.load(f)
        doc["lines"].pop()
        with open(self.spec["out"], "w") as f:
            json.dump(doc, f)
        self.kit.filled = []
        got = self.run_it()
        self.assertEqual([g["id"] for g in got], ["w0001a", "w0002a"])
        self.assertEqual(len(self.kit.filled), 1)
        np.testing.assert_array_equal(np.fromfile(self.spec["sound"], "<f4"), first)

    def test_progress_counts_every_mute(self):
        said = []
        self.run_it(on_progress=lambda n, t: said.append((n, t)))
        self.assertEqual((said[0], said[-1]), ((0, 1), (1, 1)))


if __name__ == "__main__":
    unittest.main()
