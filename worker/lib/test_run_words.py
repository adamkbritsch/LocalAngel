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


class Stopped(BaseException):
    """An AI session took the worker's card."""


class Kit(object):
    def __init__(self):
        self.filled, self.instead, self.heard_calls, self.listened = [], {}, 0, []
        self.lasts = None                                   # sentences said until a stop
        self.spells = False                                 # is there an aligner?

    def prints(self, sounds):
        return [None if not len(x) or np.abs(x).max() < 1e-4 else np.eye(4)[0] for x in sounds]

    def lift(self, x):
        return x

    def talks(self, x):
        return not self.words_in(np.asarray(x), 16000) == ["now"]          # the film's noise

    vocab = dict((c, i) for i, c in enumerate(["<pad>", "|"] + list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")))

    def letters(self, sounds):
        """Each word's letters, one after the other from where its tone begins, fifty frames a second."""
        out = []
        for x in sounds:
            x, n = np.pad(np.asarray(x), (240, 560)), len(x) // 320
            y = np.full((n, len(self.vocab)), -14.0)
            about = np.stack([x[320 * t:320 * t + 800] for t in range(n)])
            tones = np.abs(np.fft.rfft(about * np.hanning(800), 4000, axis=1)).argmax(axis=1) * 4.0
            told = [min(PITCH, key=lambda w: abs(PITCH[w] - f)) if loud >= .003 else ""
                    for f, loud in zip(tones, np.abs(about[:, 300:500]).max(axis=1))]
            t = 0
            while t < n:
                e = t
                while e < n and told[e] == told[t]:
                    e += 1
                y[t:e, 0] = np.log(.94)
                text = told[t].upper() if e - t > 2 else ""
                text = "".join(" " + c if c == text[k - 1:k] else c for k, c in enumerate(text))    # two of one letter
                step = 2 if e - t > 2 * len(text) else (e - t) / float(max(1, len(text)))
                for k, c in enumerate(text):
                    if c != " ":
                        at = t + int(k * step)
                        y[at] = -14.0
                        y[at, self.vocab[c]] = np.log(.94)
                t = e
            out.append(y)
        return out if self.spells else [None] * len(sounds)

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
        if self.lasts is not None:
            if self.lasts < len(self.filled) + 1:
                raise Stopped()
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


class Said(object):
    """A film of tones with a sentence in it, and the worker asked for the words of its mutes."""
    spells = False
    talk = []
    avoid = []
    told = None                                     # the mutes the worker is told, if not the film's
    anew = {}
    elsewhere = []

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.film = np.zeros(40 * FILM, np.float32)
        self.say(10.0, "put out the fucking cigarette im eating")
        self.never = [[11.5, 12.0]]
        self.kit = Kit()
        self.kit.spells = self.spells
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
                     "sentences": self.asked, "never": self.told or self.never, "avoid": self.avoid, "talk": self.talk,
                     "anew": self.anew, "elsewhere": self.elsewhere,
                     "sound": os.path.join(self.d, "voices.f32"), "out": os.path.join(self.d, "said.json")}
        return rv.run(self.spec, self.kit, **k)["lines"]


class WordsTests(Said, unittest.TestCase):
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

    def scraps(self, *lost):
        """A listener makes nothing of what is left beside the mute; the first pass, which heard the
        whole film, did."""
        real = self.kit.hear
        self.kit.hear = lambda sounds: ["" if t in lost else t for t in real(sounds)]
        self.kit.talks = lambda x: False

    HEARD = [["Put", 10.0, 10.5], ["out", 10.5, 11.0], ["the", 11.0, 11.5], ["cigarette", 12.0, 12.5], ["I'm", 12.5, 13.0],
             ["eating.", 13.0, 13.5]]

    def test_what_is_heard_of_the_sentence_is_told(self):
        """All the sound a word was learned from, for the engine to look for a swear word nobody muted
        (voices.settle)."""
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["learned"]), (True, ["put out the", "cigarette im eating"]))
        (a, b), (c, d) = got["info"]["learned_at"]              # and when each was said, by the film
        lo, hi = got["lo"] / float(rv.RATE), got["hi"] / float(rv.RATE)
        self.assertTrue(a < b <= lo and lo - b < .5 and hi <= c < d and c - hi < .5, got["info"]["learned_at"])

    def test_a_refused_word_is_made_with_other_seeds(self):
        """The same ones give the same take (engine/voices.py's `refused`)."""
        self.run_it()
        self.anew = {"w0001a": 2}
        if os.path.exists(self.spec["out"]):
            os.remove(self.spec["out"])
        got, = self.run_it()
        self.assertTrue(got["ok"])
        before, after = self.kit.filled[0][3], self.kit.filled[-1][3]
        self.assertEqual((len(before), set(before) & set(after)), (len(after), set()))

    def test_what_the_first_pass_heard_beside_a_mute_is_known(self):
        """Live-caught 2026-12-29 (Drive, 0:32:24): a third of a second of a line, and its words were taken for muted."""
        self.scraps("put out the")
        self.asked[0]["heard"] = self.HEARD
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "flipping"))
        self.assertEqual(self.kit.filled[0][2], LINE)

    def test_and_so_is_a_line_the_subtitles_leave_out(self):
        self.scraps("put out the", "cigarette im eating")
        self.asked[0].update(line="", heard=self.HEARD)
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "flipping"))
        self.setUp()
        self.scraps("put out the", "cigarette im eating")
        self.asked[0]["line"] = ""
        self.assertEqual(self.run_it()[0]["why"], rv.NOBODY_NEAR)

    def test_what_is_left_to_hear_is_believed_where_it_says_as_much(self):
        """The mute cut a word the first pass heard whole."""
        self.asked[0]["heard"] = [["Foot", 10.0, 10.5], ["out", 10.5, 11.0], ["the", 11.0, 11.5]]
        self.run_it()
        self.assertEqual(self.kit.filled[0][2], LINE)

    def test_an_oh_beside_the_mute_is_told_to_the_model(self):
        """The line of the subtitle has none (gapword.calls)."""
        real = self.kit.hear
        self.kit.hear = lambda sounds: [{"put out the": "put out the oh"}.get(t, t) for t in real(sounds)]
        self.asked[0]["heard"] = self.HEARD[:3] + [["Oh,", 11.3, 11.48]] + self.HEARD[3:]
        self.run_it()
        self.assertEqual(self.kit.filled[0][2], LINE.replace("flipping", "oh flipping"))

    def test_more_than_can_be_said_in_a_mute_is_beside_it(self):
        """Somebody talks there and the listener makes nothing of it (Pulp Fiction, 0:08:44)."""
        real = self.kit.hear
        self.kit.hear = lambda sounds: [{"cigarette im eating": "-"}.get(t, t) for t in real(sounds)]
        self.asked[0]["turns"] = [[10, 14]]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "flipping"))
        self.assertEqual(self.kit.filled[0][2], "Put out the flipping cigarette, I'm eating.")

    def test_the_next_persons_word_at_the_edge_is_the_films_own(self):
        self.asked[0]["line"] = "Put out the flipping.\nNow, cigarette. I'm eating."
        real = self.kit.hear
        self.kit.hear = lambda sounds: [t.replace("flipping cigarette", "flipping now cigarette") for t in real(sounds)]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["heard"], "alone" in got["info"]), (True, "flipping", False))

    def test_at_the_very_last_the_clean_word_alone(self):
        """Its neighbour comes out as something else every time; the word itself is better than nothing."""
        self.never = [[11.0, 12.0]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.0, 12.0, "flipping")]
        self.kit.instead["the"] = "now"
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], got["info"]["round"]), (True, "flipping", 3))
        self.assertEqual(self.kit.filled[-1][2], "Put out flipping cigarette, I'm eating.")

    def test_a_line_that_is_all_in_its_mute_is_not_said_in_a_neighbours_voice(self):
        self.asked[0]["line"] = "Put out the.\nFlipping!\nCigarette, I'm eating."
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, rv.WHOSE))
        self.assertEqual(self.kit.filled, [])

    def test_a_voice_in_the_time_of_the_line_is_the_lines(self):
        """A listener leaves out a short word beside a mute: "with you" (Drive, 0:22:16)."""
        self.asked[0].update(line="Put out the.\nFlipping!\nCigarette, I'm eating.", turns=[[10, 11.4], [11.4, 12.4], [12.6, 14]])
        self.assertTrue(self.run_it()[0]["ok"])
        self.setUp()
        self.asked[0].update(line="Put out the.\nFlipping!\nCigarette, I'm eating.", turns=[[10, 11.5], [11.5, 12.1], [12.1, 14]])
        self.assertEqual(self.run_it()[0]["why"], rv.WHOSE)

    def test_a_quiet_word_beside_a_loud_one_is_a_voice_too(self):
        """"With you", murmured, and the next one calls out: only the loud one was left of it."""
        self.asked[0].update(line="Put out the.\nFlipping!\nCigarette, I'm eating.", turns=[[10, 11.4], [11.5, 12.5], [12.5, 14]])
        for a, b, k in ((10, 12, .1), (12, 12.5, .06), (12.5, 13.5, 8.0)):
            self.film[int(a * FILM):int(b * FILM)] *= k
        self.assertEqual(self.run_it()[0]["why"], "")

    def test_what_the_subtitles_have_a_line_for_is_no_noise(self):
        self.kit.talks = lambda x: False
        real = self.kit.hear
        self.kit.hear = lambda sounds: [{"cigarette im eating": "before you hire this", "put out the": "oh"}.get(t, t)
                                        for t in real(sounds)]
        self.asked[0]["turns"] = [[10, 14]]
        self.assertEqual(self.run_it()[0]["why"], "")
        self.setUp()
        self.kit.talks, real = (lambda x: False), self.kit.hear
        self.kit.hear = lambda sounds: ["thank you" for _t in real(sounds)]
        self.asked[0]["turns"] = [[11.4, 12.1]]
        self.assertEqual(self.run_it()[0]["why"], rv.NOBODY_NEAR)

    def test_a_refused_word_says_what_was_asked_and_what_was_heard(self):
        self.kit.instead = {"flipping": "fucking"}
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (False, "flipping"))
        self.assertEqual(got["info"]["beside"], ["put out the", "cigarette im eating"])
        self.assertTrue(got["info"]["tried"])

    def test_a_round_that_breaks_leaves_nothing_and_costs_no_other(self):
        """Live-caught 2026-12-29: a word that was refused after a break still had the notes of its good take."""
        self.asked.append(dict(self.asked[0], id="w0002", gaps=[self.gap("w0002a", 11.5, 12.0, "flipping")]))
        self.kit.prints = lambda sounds: [np.eye(4)[int(len(x) < 16000)] for x in sounds]    # like nobody: more rounds
        whole, real, asked = self.run_it(), self.kit.hear, []
        for worse in (False, True):                                 # after it, all as before, or nothing good again
            os.remove(self.spec["out"])
            del asked[:]

            def hear(sounds):
                asked.append(1)
                if len(asked) == 3:                                 # after a first round that was good
                    raise RuntimeError("no")
                if len(asked) > 3 and worse:
                    self.kit.instead = {"flipping": "fucking"}
                return real(sounds)
            self.kit.hear = hear
            got = self.run_it()
            self.assertGreater(len(asked), 4)
            self.assertEqual([(g["ok"], g["info"]["heard"], g["info"]["round"]) for g in got], [(True, "flipping", 0)] * 2)
            if not worse:
                self.assertEqual(got, whole)

    def test_the_last_round_is_made_again_when_it_breaks(self):
        """It says the word alone. What it had begun to do was taken for done, and the word was never said."""
        self.say(20.0, "put out the fucking cigarette im eating")
        self.never = [[11.0, 12.5], [21.0, 22.5]]
        self.asked = [{"id": n, "a": a - .2, "b": a + 3.8, "line": LINE, "gaps": [self.gap(n + "a", a + 1, a + 2.5, "flipping")]}
                      for n, a in (("w0001", 10.0), ("w0002", 20.0))]
        self.kit.instead["the"] = "for"
        whole, real, broken = self.run_it(), self.kit.hear, []
        self.assertEqual([(g["ok"], g["info"]["round"]) for g in whole], [(True, 3)] * 2)
        os.remove(self.spec["out"])
        del self.kit.filled[:]

        def hear(sounds):
            if not broken and self.kit.filled and self.kit.filled[-1][3][0] >= 3000:
                broken.append(1)
                raise RuntimeError("no")
            return real(sounds)
        self.kit.hear = hear
        self.assertEqual((self.run_it(), broken), (whole, [1]))

    def test_who_says_it_is_told_where_it_is_sure(self):
        """One id for the whole film (docs/NEW-AUDIO.md)."""
        mine = [PITCH[w] for w in "put out the cigarette im eating flipping".split()]

        def prints(sounds):
            out = []
            for x in sounds:
                w = self.kit.words_in(np.asarray(x), 16000)
                out.append(np.eye(4)[0 if w and PITCH[w[0]] in mine else 1] if w else None)
            return out
        self.kit.prints = prints
        for at in (20.0, 24.0, 28.0, 32.0):
            self.say(at, "we pay for this piece of shrimp")
        self.say(1.0, "put out the cigarette im eating put out the cigarette im eating put out")
        self.say(14.5, "put out the cigarette im eating put out the cigarette")
        self.asked[0]["turns"] = [[9.9, 13.6]]
        self.talk = [{"a": 14.5, "b": 19.5, "text": "d"}, {"a": 1.0, "b": 8.0, "text": "a"}, {"a": 9.9, "b": 11.4, "text": "b"}] + \
            [{"a": at, "b": at + 3.5, "text": "c"} for at in (20.0, 24.0, 28.0, 32.0)]
        self.assertEqual(self.run_it()[0]["who"], 1)
        self.setUp()
        self.kit.prints, self.talk = prints, self.talk
        self.assertIsNone(self.run_it()[0]["who"])          # when the line was said nobody knows

    def test_and_the_other_words_beside_it_are(self):
        self.say(20.0, "we pay for this fucking piece of fucking now")
        self.never += [[22.0, 22.5], [23.5, 24.0]]
        self.asked = [{"id": "w0002", "a": 19.8, "b": 24.8, "line": "We pay for this fudging piece of.\nShrimp!\nNow",
                       "gaps": [self.gap("w0002a", 22.0, 22.5, "fudging"), self.gap("w0002b", 23.5, 24.0, "shrimp")]}]
        one, two = self.run_it()
        self.assertEqual((one["ok"], two["ok"], two["why"]), (True, False, rv.WHOSE))
        _x, gaps, text, _s = self.kit.filled[0]
        self.assertEqual((len(gaps), text), (1, "We pay for this fudging piece of. Now"))

    def test_a_word_without_a_line_belongs_to_who_speaks_right_up_to_it(self):
        self.asked[0]["line"] = ""
        self.assertTrue(self.run_it()[0]["ok"])
        self.setUp()
        self.asked[0]["line"] = ""
        self.film[int(11.0 * FILM):int(11.5 * FILM)] = 0
        self.film[int(12.0 * FILM):int(12.5 * FILM)] = 0
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, rv.WHOSE))

    def long(self, line, word):
        self.film[int(11.0 * FILM):int(13.0 * FILM)] = 0
        self.never = [[11.0, 13.0]]
        self.asked[0].update(gaps=[self.gap("w0001a", 11.0, 13.0, word)], line=line)
        got, = self.run_it()
        return got["ok"], got["why"]

    def test_a_long_mute_has_the_rest_of_its_line_said_in_it(self):
        self.assertEqual(self.long("Put out the flipping cigarette. I'm eating.", "flipping"), (True, ""))

    def heard_in(self, a, b):
        """What is said from `a` to `b` seconds after the mute begins, in the take."""
        x = np.fromfile(self.spec["sound"], "<f4")
        self.assertEqual(len(x), 2 * OUT)                   # the take is as long as its mute
        return Kit.words_in(x[int(a * OUT):int(b * OUT)], OUT)

    def test_a_long_mute_has_the_word_right_beside_who_says_it(self):
        """No mute is to be left empty. Two seconds of quiet with one word in them: said at the pace of talk, after what its speaker is heard to say."""
        self.assertEqual(self.long("Put out now.\nEating!", "now"), (True, ""))
        self.assertEqual((self.heard_in(0, .4), self.heard_in(.9, 2)), (["now"], []))
        (_x, ((lo, hi),), _t, _s), = self.kit.filled
        self.assertEqual(lo, int(round(1.2 * FILM)))
        self.assertLess(hi - lo, FILM)

    def test_or_right_before_it(self):
        self.assertEqual(self.long("Put out.\nFlipping eating.", "flipping"), (True, ""))
        self.assertEqual((self.heard_in(0, 1), self.heard_in(1.6, 2)), ([], ["flipping"]))

    def test_and_of_two_people_in_it_what_the_other_says_is_left(self):
        self.assertEqual(self.long("Put out the.\nCigarette flipping eating.", "flipping"), (True, ""))
        self.assertEqual(self.kit.filled[0][2], "Put out Cigarette flipping eating.")

    def test_a_long_mute_with_a_word_no_line_has_is_left(self):
        """Nobody knows where in it that is, nor who else speaks."""
        self.assertEqual(self.long("Put out the cigarette.", "flipping"), (False, rv.TOO_LONG))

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
        """It is to be that character's voice."""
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

    def test_a_worker_stopped_after_every_round_makes_the_same_and_nothing_twice(self):
        """Also what a sentence has already: its best take so far, and how short its words have become."""
        self.say(20.0, "we pay for this fucking piece of fucking now")
        self.say(30.0, "put out the fucking cigarette im eating")
        self.say(5.0, "put out the fucking im eating")
        self.never += [[22.0, 22.5], [23.5, 24.0], [31.0, 32.5], [6.5, 7.0]]
        self.asked += [{"id": "w0002", "a": 19.8, "b": 24.8, "line": "We pay for this fudging piece of shrimp now",
                        "gaps": [self.gap("w0002a", 22.0, 22.5, "fudging"), self.gap("w0002b", 23.5, 24.0, "shrimp")]},
                       {"id": "w0003", "a": 29.8, "b": 33.8, "line": LINE, "gaps": [self.gap("w0003a", 31.0, 32.5, "flipping")]},
                       # The word alone is all there is time for, and does not come out: no round is left for it.
                       {"id": "w0004", "a": 4.8, "b": 8.3, "line": "Put out the cigarette shrimp, I'm eating.",
                        "gaps": [self.gap("w0004a", 6.5, 7.0, "shrimp")]}]
        self.kit.instead.update({("fudging", 0): "fucking", "shrimp": "fucking", "the": "for", ("cigarette", 0): "now"})
        instead = self.kit.instead
        whole = self.run_it()
        once = [(text, seeds) for _x, _g, text, seeds in self.kit.filled]
        self.assertEqual([g["ok"] for g in whole], [True, True, False, True, False])
        self.assertGreater(len(once), 6)
        with open(self.spec["sound"], "rb") as f:
            sound = f.read()
        os.remove(self.spec["out"])
        asked, got = [], None
        with mock.patch.object(rv, "AT_ONCE", 3):           # three takes at most between two saves
            for _ in range(30):
                self.kit = Kit()
                self.kit.spells, self.kit.instead, self.kit.lasts = self.spells, instead, 3
                try:
                    got = self.run_it()
                except Stopped:
                    pass
                asked += [(text, seeds) for _x, _g, text, seeds in self.kit.filled]
                if got:
                    break
        self.assertEqual(got, whole)
        self.assertEqual(sorted(set(asked)), sorted(set(once)))
        self.assertLessEqual(len(asked), len(once) + 2 * 3)
        with open(self.spec["sound"], "rb") as f:
            self.assertEqual(f.read(), sound)
        with open(self.spec["out"]) as f:
            self.assertNotIn("open", json.load(f))

    def test_a_sentence_that_breaks_the_model_late_keeps_the_word_it_had(self):
        self.say(20.0, "we pay for this fucking piece of fucking now")
        self.never += [[22.0, 22.5], [23.5, 24.0]]
        self.asked = [{"id": "w0002", "a": 19.8, "b": 24.8, "line": "We pay for this fudging piece of shrimp now",
                       "gaps": [self.gap("w0002a", 22.0, 22.5, "fudging"), self.gap("w0002b", 23.5, 24.0, "shrimp")]}]
        self.kit.instead["shrimp"] = "fucking"
        real = self.kit.fill

        def breaks(x, gaps, text, seeds):
            if seeds[0] >= 1000:
                raise ValueError("no")
            return real(x, gaps, text, seeds)
        self.kit.fill = breaks
        one, two = self.run_it()
        self.assertEqual((one["ok"], two["ok"]), (True, False))
        self.assertIn("could not be made", two["why"])

    def test_progress_counts_every_mute(self):
        said = []
        self.run_it(on_progress=lambda n, t: said.append((n, t)))
        self.assertEqual((said[0], said[-1]), ((0, 1), (1, 1)))


class LetterTests(WordsTests):
    """The same with an aligner that tells the letters, and what only that can do."""
    spells = True

    def listener(self, **says):
        """A listener who writes down what he likes: `says` of "put_out_the" for that piece."""
        real = self.kit.hear
        says = dict((k.replace("_", " "), v) for k, v in says.items())
        self.kit.hear = lambda sounds: [says.get(t, t) for t in real(sounds)]

    def test_what_a_listener_made_up_is_not_given_to_the_voice(self):
        """Drive, 0:04:58: a question word nobody says stood in the first pass, a second too early, and came out of the
        mute instead of the subtitle's."""
        self.film[int(11.0 * FILM):int(11.5 * FILM)] = 0
        self.never = [[11.0, 12.0]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.0, 12.0, "flipping")]
        self.asked[0]["heard"] = [["Put", 10.0, 10.3], ["out", 10.3, 10.6], ["now", 10.6, 10.8], ["we", 10.8, 10.95]]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "the flipping"))
        self.assertEqual(self.kit.filled[0][2], LINE)

    def test_what_the_film_says_beside_a_mute_is_not_said_again(self):
        """Pulp Fiction, 0:34:16: the film says it, a listener makes something else of it."""
        self.listener(put_out_the="Thank you.")
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "flipping"))
        self.assertEqual(self.kit.filled[0][2], LINE)

    def test_a_word_the_listener_only_expects_is_no_word(self):
        """He writes down the "the" that should be there; its letters are not."""
        self.never = [[11.0, 12.0]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.0, 12.0, "flipping")]
        self.kit.instead["the"] = "now"
        self.listener(put_out_now_flipping_cigarette_im_eating="put out the flipping cigarette im eating",
                      now_flipping="the flipping")
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], got["info"]["round"]), (True, "flipping", 3))
        self.assertTrue(min(got["info"]["letters"]) > rv.CLEAR, got["info"])

    def test_a_word_that_is_barely_to_be_heard_is_said_again_and_the_clearest_is_kept(self):
        real = self.kit.letters

        def mumbled(takes):
            """The first `takes` said are mumbled."""
            def letters(sounds):
                out = real(sounds)
                for y in out if 1 <= len(self.kit.filled) <= takes else []:
                    y[:, 1:] -= 3
                    y[:, 0] = np.log(.94)
                return out
            return letters
        self.kit.letters = mumbled(1)
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["round"], got["info"]["letters"]), (True, 1, [0.0]))
        self.setUp()
        real = self.kit.letters                                          # and if there is no clearer one, that one
        self.kit.letters = mumbled(9)
        got, = self.run_it()
        self.assertEqual((got["ok"], len(self.kit.filled)), (True, 3))
        self.assertTrue(rv.CLEAR < got["info"]["letters"][0] < rv.WELL, got["info"])

    def test_a_clean_word_whose_letters_are_not_there_is_none(self):
        self.kit.instead["flipping"] = "shrimp"
        self.listener(put_out_the_shrimp_cigarette_im_eating=LINE, shrimp="flipping")
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, rv.UNCLEAR))

    def test_a_take_is_not_refused_for_the_films_own_words_beside_it(self):
        """What the subtitle leaves out is told to the model when its letters are there: no word is too many then."""
        self.asked[0]["line"] = "Put out the flipping."
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["heard"], "alone" in got["info"]), (True, "flipping", False))
        self.assertEqual(self.kit.filled[0][2], "Put out the flipping. cigarette im eating")

    def test_an_oh_beside_the_mute_is_told_to_the_model(self):
        """Not one that has no letters, whoever heard it."""
        self.listener(put_out_the="put out the oh")
        self.asked[0]["heard"] = self.HEARD[:3] + [["Oh,", 11.3, 11.48]] + self.HEARD[3:]
        self.run_it()
        self.assertEqual(self.kit.filled[0][2], LINE)

    def test_what_the_subtitles_have_a_line_for_is_no_noise(self):
        """Nor is what has the letters of the line, whatever a listener makes of it; and music has none."""
        self.kit.talks = lambda x: False
        self.listener(put_out_the="thank you", cigarette_im_eating="thank you")
        self.assertEqual(self.run_it()[0]["why"], "")
        self.setUp()
        self.kit.talks = lambda x: False
        self.listener(now="thank you")
        self.film[:] = 0
        self.say(10.0, "now now now fucking now now now")
        self.assertEqual(self.run_it()[0]["why"], rv.NOBODY_NEAR)

    def test_a_letter_at_the_very_edge_of_a_mute_is_the_films(self):
        """The aligner names a letter where it is sure of it, and that is a frame into the silence as often as not."""
        b = {"letters": np.arange(100), "ends": [(0, 24000), (36000, 48000)]}
        self.assertEqual([(int(x[0]), int(x[-1])) for x in (rv._beside(b, 0), rv._beside(b, 1))], [(0, 50), (74, 99)])

    def half(self, word, at, long, behind=True, finished=False):
        """The mute took half of `word`: `long` seconds of it are left from `at` on, without three of its letters.
        `finished`: whatever the voice says beside it makes a whole word of it."""
        lo = int(at * FILM)
        self.film[lo:lo + FILM // 2] = 0
        self.film[lo:lo + int(long * FILM)] = tone(word, long)
        real, f, n = self.kit.letters, int(round((at - 9.8) * 50)), int(round(long * 50))
        gone = [self.kit.vocab[c] for c in (word[:3] if behind else word[-3:]).upper()]

        def letters(sounds):
            out = real(sounds)
            for x, y in zip(sounds, out):
                near = lambda k: self.kit.words_in(np.asarray(x)[320 * k:320 * (k + 3)], 16000)
                rest, begun = near(f - 4 if behind else f + n + 1), near(f if behind else f + n - 3)
                if word in begun and not (rest if finished else word in rest):      # nobody says the rest of it
                    where = slice(max(0, f - 1), f + n + 1)
                    y[where][:, gone] = -14.0
                    y[where, 0] = np.where(y[where, 1:].max(axis=1) < -1, np.log(.94), y[where, 0])
            return out
        self.kit.letters = letters

    def test_a_word_the_mute_cut_in_half_is_said_whole(self):
        """Drive, 1:15:04: the clean word came, and behind it half a "come"."""
        self.half("cigarette", 12.0, .24)
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], len(got["info"]["letters"])), (True, "flipping cigarette,", 2))
        self.assertEqual(got["lo"], int(11.5 * OUT))
        self.assertTrue(12.2 <= got["hi"] / float(OUT) <= 12.3, got["hi"] / float(OUT))     # to where it ends
        x, gaps, text, _s = self.kit.filled[-1]
        self.assertEqual((text, np.abs(x[gaps[0][0]:gaps[0][1]]).max()), (LINE, 0))         # and the film's half is out
        self.assertEqual([round((g[0][1] - g[0][0]) / float(FILM), 1) for _x, g, _t, _s in self.kit.filled], [.5, .7])
        self.assertEqual(os.path.getsize(self.spec["sound"]), 4 * (got["hi"] - got["lo"]))

    def test_the_film_keeps_a_word_that_is_whole_in_the_finished_sentence(self):
        """The voice says the missing half of it: nothing is made a second time."""
        self.half("cigarette", 12.0, .24, finished=True)
        got, = self.run_it()
        self.assertEqual((got["info"]["said"], got["hi"], len(self.kit.filled)), ("flipping", 12 * OUT, 1))
        self.assertEqual(len(got["info"]["edges"]), 2)

    def test_the_surer_of_the_two_takes_is_kept(self):
        """In 21 places of two films the word said whole was clearer in 5 and less clear in 3."""
        for how in ("heard as another", "less sure", "it breaks"):
            self.setUp()
            self.half("cigarette", 12.0, .24)
            real, sure = self.kit.fill, rv._sure

            def fill(x, gaps, text, seeds):
                if gaps[0][1] - gaps[0][0] > .6 * FILM:
                    if how == "it breaks":
                        raise ValueError("no")
                    self.kit.instead = {"cigarette": "now"} if how == "heard as another" else {}
                return real(x, gaps, text, seeds)
            self.kit.fill = fill
            with mock.patch.object(rv, "_sure", (lambda info, grown=(): -9.0 if grown else sure(info))
                                   if how == "less sure" else sure):
                got, = self.run_it()
            self.assertEqual((got["ok"], got["info"]["said"], got["lo"], got["hi"]),
                             (True, "flipping", int(11.5 * OUT), 12 * OUT), how)
            self.assertEqual(os.path.getsize(self.spec["sound"]), 4 * (got["hi"] - got["lo"]))

    def test_a_sentence_that_cannot_be_made_ready_costs_itself(self):
        self.kit.lift = mock.Mock(side_effect=ValueError("no"))
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, "it could not be made: no"))

    def test_a_sentence_said_once_more_is_done_with(self):
        """However little the longer take is like its speaker: more rounds would be made for the shorter mute."""
        self.half("cigarette", 12.0, .24)
        real = self.kit.prints
        self.kit.prints = lambda sounds: [None if v is None else np.eye(4)[1] if .6 < len(x) / 16000.0 < 1.0 else v
                                          for x, v in zip(sounds, real(sounds))]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], got["info"]["like"]), (True, "flipping cigarette,", 0.0))
        self.assertEqual([(round((g[0][1] - g[0][0]) / float(FILM), 1), len(s)) for _x, g, _t, s in self.kit.filled],
                         [(.5, 1), (.7, 1), (.7, 2)])
        self.assertEqual(os.path.getsize(self.spec["sound"]), 4 * (got["hi"] - got["lo"]))

    def test_how_sure_a_take_is(self):
        """By its least sure word, those the mute touches with it, but not one that is no longer cut."""
        info = {"letters": [-.1, -2.5], "edges": [-6.0, -3.0]}
        self.assertEqual([rv._sure(info), rv._sure(info, {0}), rv._sure(info, {0, 1})], [-6.0, -3.0, -2.5])
        self.assertEqual(rv._sure({"letters": [-.1], "edges": [None, -.2]}), -.2)

    def test_a_mute_too_short_for_its_word_takes_the_half_beside_it(self):
        self.film[int(11.5 * FILM):int(11.8 * FILM)] = 0
        self.never = [[11.8, 12.0]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.8, 12.0, "flipping")]
        with mock.patch.object(rv, "RUSHED", 38.0):
            self.assertEqual(self.run_it()[0]["why"], rv.NO_ROOM)
        self.setUp()
        self.film[int(11.5 * FILM):int(11.8 * FILM)] = 0
        self.never = [[11.8, 12.0]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.8, 12.0, "flipping")]
        self.half("cigarette", 12.0, .28)
        with mock.patch.object(rv, "RUSHED", 38.0):
            got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "flipping cigarette,"))

    def test_a_mute_does_not_grow_up_to_another(self):
        """Neither a word's nor a scene's: each keeps its own place. The word stays the film's then."""
        for never, avoid in (([[11.5, 12.0], [12.25, 12.6]], []), ([[11.5, 12.0]], [[12.2, 13.0]])):
            self.setUp()
            self.half("cigarette", 12.0, .24)
            self.never, self.avoid = never, avoid
            got, = self.run_it()
            self.assertEqual((got["lo"], got["hi"]), (int(11.5 * OUT), 12 * OUT), (never, avoid))

    def test_an_answer_says_that_the_words_beside_it_were_looked_at(self):
        """One from before that is asked for again (engine/voices.keepable)."""
        self.assertIs(self.run_it()[0]["info"]["whole"], True)
        self.setUp()
        self.kit.spells = False
        self.assertNotIn("whole", self.run_it()[0]["info"])

    def test_so_is_one_before_the_mute(self):
        self.asked[0]["line"] = "Put out shrimp, flipping cigarette, I'm eating."
        self.half("shrimp", 11.26, .24, behind=False)
        self.film[int(11.0 * FILM):int(11.26 * FILM)] = 0
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], got["hi"]), (True, "shrimp, flipping", 12 * OUT))
        self.assertTrue(11.2 <= got["lo"] / float(OUT) <= 11.3, got["lo"] / float(OUT))

    def test_a_word_that_goes_on_too_long_stays_as_it_is(self):
        self.half("cigarette", 12.0, .44)
        got, = self.run_it()
        self.assertEqual((got["info"]["said"], got["hi"]), ("flipping", 12 * OUT))

    def test_a_word_that_does_not_begin_at_the_mute_is_not_cut_by_it(self):
        """The actor swallows it."""
        self.half("cigarette", 12.14, .24)
        got, = self.run_it()
        self.assertEqual((got["info"]["said"], got["hi"]), ("flipping", 12 * OUT))

    def test_a_small_word_may_be_mumbled_if_all_is_heard_as_asked(self):
        """Actors do: 98 in 100 of their own words of up to three letters are told better than -7, 92 better than -4."""
        words = ["the", "flipping"]
        b = {"s": {"gaps": [{"word": "flipping"}]}, "fill": [(0, 24000)]}
        for how, heard, bad in (((-6.5, -.1), True, False), ((-6.5, -.1), False, True), ((-7.5, -.1), True, True),
                                ((-.1, -4.5), True, True)):
            with mock.patch.object(rv.byletters, "scores", return_value=list(how)):
                self.assertEqual(rv._unclear(b, 0, " ".join(words), np.zeros((60, 28)), Kit.vocab, heard), (list(how), bad))
        for word, clean in (("who", "flipping"), ("not", "flipping"), ("fig", "fig"), ("cigarette", "flipping")):
            b["s"]["gaps"][0]["word"] = clean
            with mock.patch.object(rv.byletters, "scores", return_value=[-5.0]):
                self.assertTrue(rv._unclear(b, 0, word, np.zeros((60, 28)), Kit.vocab, True)[1], word)

    def test_a_noise_has_no_word_of_the_line(self):
        """Something like a word is found in a hiss as well: what is no talk has none, and the mute says them."""
        self.film[int(13.0 * FILM):] = 0
        self.say(13.0, "now now")
        self.never = [[11.5, 13.0]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.5, 13.0, "flipping")]
        real, self.kit.talks = rv.byletters.stretch, lambda x: False
        with mock.patch.object(rv.byletters, "stretch", lambda part, words, vocab, since=True, to=True: (0, len(words))
                               if since and words[:1] == ["cigarette,"] else real(part, words, vocab, since, to)), \
                mock.patch.object(rv, "WELL", -.5):
            got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"]), (True, "flipping cigarette, I'm eating."))


class ElsewhereTests(Said, unittest.TestCase):
    """A muted line with nothing beside it to learn a voice from: said as a line behind a black screen is, from
    a calm sample of whoever says it. Who that is, the talk round it tells (whosays.py)."""
    spells = True
    talk = [{"a": 30.0, "b": 33.5, "text": "We pay for this piece of shrimp."}]

    def setUp(self):
        super(ElsewhereTests, self).setUp()
        self.say(30.0, "we pay for this piece of shrimp")
        self.film[int(9.0 * FILM):int(14.0 * FILM)] = 0                     # nobody says anything beside it
        self.asked[0]["line"] = "Flipping shrimp!"
        self.asked[0]["turns"] = [[11.4, 12.6]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.4, 12.6, "flipping")]
        self.never = [[11.4, 12.6]]
        self.said, self.sure, self.pieces = [], (0, .97), []
        self.kit.say, self.kit.tag = self.speak, lambda x: np.zeros(527)

        def who(talk, a, b, piece=None):
            self.pieces.append(piece)
            return self.sure
        told = mock.patch.object(rv.whosays.Talk, "who", who)
        told.start()
        self.addCleanup(told.stop)

    def speak(self, sample, sample_text, text, seconds, seeds):
        self.said.append((sample_text, text, round(seconds, 2)))
        ws = [self.kit.instead.get(w, w) for w in rv.spelling.words(text)]
        return np.stack([np.concatenate([tone(w, seconds / len(ws)) for w in ws]) for _s in seeds])

    def sound(self, row):
        x = np.fromfile(self.spec["sound"], "<f4")
        return x[row["offset"]:row["offset"] + row["hi"] - row["lo"]]

    def test_it_is_said_from_a_calm_sample_of_the_same_person(self):
        got, = self.run_it()
        self.assertEqual((got["ok"], got["who"], got["info"]["said"]), (True, 0, "Flipping shrimp!"))
        self.assertEqual(got["info"]["who"], [0.0, 0.0, .97])                 # by the talk, and how likely
        self.assertEqual(self.said[0][:2], ("we pay for this piece of shrimp", "Flipping shrimp!"))
        self.assertEqual((got["info"]["sample"], self.kit.filled), ([30.0, 33.5], []))
        self.assertEqual(Kit.words_in(self.sound(got), OUT), ["flipping", "shrimp"])

    def test_it_is_as_long_as_its_mute_to_the_sample(self):
        got, = self.run_it()
        self.assertEqual((got["lo"], got["hi"], len(self.sound(got))), (int(11.4 * OUT), int(12.6 * OUT), int(1.2 * OUT)))

    def test_its_letters_are_told_so_that_it_is_kept(self):
        got, = self.run_it()
        self.assertEqual((len(got["info"]["letters"]), min(got["info"]["letters"]) > rv.CLEAR), (2, True))

    def test_nobody_says_it_who_is_not_known_to(self):
        for self.sure in (None, (0, rv.whosays.SURE - .01)):
            got, = self.run_it()
            self.assertEqual((got["ok"], got["why"], self.said), (False, rv.NOBODY_NEAR, []))
            os.unlink(self.spec["out"])

    def test_other_words_are_not_it(self):
        self.kit.instead["flipping"] = "fucking"
        got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, "other words are heard in it"))

    def test_nor_is_a_line_without_a_sample(self):
        with mock.patch.object(self, "talk", [{"a": 30.0, "b": 33.5, "text": "We pay for this piece of shrimp!"}]):
            got, = self.run_it()
        self.assertEqual((got["ok"], got["why"]), (False, rv.NO_SAMPLE))

    def test_somebody_who_is_not_heard_beside_a_mute_that_took_all_of_their_line(self):
        self.say(10.0, "put out the")
        self.asked[0]["line"], self.asked[0]["turns"] = "Put out the\nFlipping shrimp!", [[9.9, 11.4], [11.4, 12.6]]
        got, = self.run_it()
        self.assertEqual((got["ok"], got["info"]["said"], got["info"]["sample"]), (True, "Flipping shrimp!", [30.0, 33.5]))

    def test_what_may_not_be_learned_from_its_own_sentence_is_learned_elsewhere(self):
        """A swear word nobody muted is heard beside it: the engine says so (voices.LEARNED_FROM_A_SWEAR_WORD)."""
        self.say(10.0, "put out the")
        self.say(12.6, "cigarette im eating")
        self.asked[0]["line"], self.asked[0]["turns"] = LINE, [[9.9, 14.2]]
        self.asked[0]["gaps"] = [self.gap("w0001a", 11.5, 12.5, "flipping")]
        got, = self.run_it()
        self.assertEqual((got["ok"], self.said), (True, []))
        os.unlink(self.spec["out"])
        self.elsewhere, self.pieces = ["w0001a"], []
        got, = self.run_it()
        self.assertEqual(self.pieces, [None])                                  # and nothing of it is listened to
        self.assertEqual((got["ok"], got["info"]["said"], got["info"]["sample"]), (True, "flipping", [30.0, 33.5]))

    def test_the_rest_of_its_sentence_is_made_without_it(self):
        self.say(20.0, "we pay for this fucking piece of fucking fucking now")
        self.never = [[22.0, 22.5], [23.5, 24.5]]
        self.asked = [{"id": "w0002", "a": 19.8, "b": 25.3, "line": "We pay for this fudging piece of shrimp now", "turns": [[19.9, 25.2]],
                       "gaps": [self.gap("w0002a", 22.0, 22.5, "fudging"), self.gap("w0002b", 23.5, 24.5, "shrimp")]}]
        self.elsewhere = ["w0002b"]
        one, two = self.run_it()
        self.assertEqual((one["ok"], two["ok"], two["info"]["said"], two["info"]["sample"]), (True, True, "shrimp", [30.0, 33.5]))
        _x, gaps, text, _s = self.kit.filled[0]
        self.assertEqual((len(gaps), text), (1, "We pay for this fudging piece of now"))


if __name__ == "__main__":
    unittest.main()
