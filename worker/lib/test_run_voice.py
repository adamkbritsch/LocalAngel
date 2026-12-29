"""The voice worker (run_voice.py) with stand-ins for its models: a "voice" here is a tone, and a
line said in it is that tone with the line's words written beside it."""
import contextlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np

import run_voice as rv
import voiceprint

FILM, OUT = rv.FILM_RATE, rv.RATE


class WordTests(unittest.TestCase):
    RIGHT = (("Fabienne?", "Fabian?"), ("a pot belly", "a potbelly."), ("Is it?", "Is it?"),
             ("It is very...", "It is very."), ("I'd wear it.", "I\u2019d wear it"),
             ("You came at 6?", "You came at six?"), ("Okay.", "OK."), ("I'm goin' to it.", "I'm going, too, it."),
             ("You got to go", "You gotta go."), ("Get 'em out.", "Get them out"), ("They drown 'em in it.", "They drown him in it."),
             # what they say, as a listener's grammar has it
             ("I been saying that.", "I've been saying that."), ("They been here.", "They've been here"),
             ("dead fella storage", "Dead fellas storage"), ("Deadfella storage", "Deadfellas storage"), ("It's your turn.", "It's you're turn."))
    WRONG = (("Is it?", "Had some. Is it?"), ("Get them out.", "Get him out."), ("My fella is here.", "My fellas is here."),
             ("I have it.", "I've it."), ("We go there.", "We've go there."), ("Get him out.", "Get 'em all out."), ("I would punch you in it.", "I would punch."),
             ("I can go.", "I can't go."), ("We are in danger.", "We are in danger. Wait."),
             ("Pot bellies.", "Put bills."), ("Go on.", "Gone in."),
             ("Yes, I did.", ""), ("No.", "Thank you."), ("Yes.", "Yeah, yes."),
             # it has to stay with the story
             ("Don't listen.", "Don't listened."), ("But you first.", "But you're first."),
             # a vowel makes another word, and now and then the very one it stands for
             ("What the fudge", "That the fudge"), ("Where is she?", "Whore is she?"), ("Give it up.", "Gave it up."),
             ("I was botching it.", "I was bitching it."), ("She is wearing it.", "She is whoring it."),
             ("I want it.", "I won't it."), ("It's your one.", "Is your one."), ("I'm going to it.", "I'm going it."))

    def test_a_listener_leaves_out_an_uh(self):
        """whisper writes hardly any, and the voice says it: the letter aligner told 95 of 96 takes
        made with one from every one of 96 made without."""
        for line, heard in (("You had two, uh...", "You had two."), ("Ahh. Come here, little one.", "Come here, little one."),
                            ("Right. Uh, Cyrus is on it.", "Right, Cyrus is on it."), ("Um, I think so.", "I think so."),
                            ("Uhh, Cyrus is on it.", "Uh, Cyrus is on it."), ("Uh, Fabienne is here.", "Fabian is here.")):
            self.assertEqual(rv.misheard(line, heard), "", line)

    def test_but_nothing_else_may_be_missing_and_none_be_added(self):
        for line, heard in (("Um, I think so.", "I think."), ("Uh, he did not.", "He did."), ("I think so.", "Um, I think so."),
                            ("Uh-huh, I did.", "Huh, I did."), ("Uh-oh, he is back.", "Oh, he is back."),
                            ("Uh-uh, I will go.", "I will go."), ("Uhuh, I will go.", "I will go."), ("Oh, I think so.", "I think so.")):
            self.assertEqual(rv.misheard(line, heard), "other words are heard in it", line)
        self.assertEqual(rv.misheard("Uh...", "You."), "other words are heard in it")
        self.assertEqual(rv.misheard("Uh...", ""), "no words are heard in it")

    def test_the_same_words_however_they_are_spelled(self):
        for line, heard in self.RIGHT:
            self.assertEqual(rv.misheard(line, heard), "", (line, heard))

    def test_other_words_more_words_or_fewer(self):
        for line, heard in self.WRONG:
            self.assertTrue(rv.misheard(line, heard), (line, heard))


def talking(rows):
    return [{"a": a, "b": b, "text": t} for a, b, t in rows]


class SampleTests(unittest.TestCase):
    TALK = talking([(0, 3, "I was at home."), (3.2, 6, "It was a quiet evening."),   # 0: 6 s of voice 0
                    (6.1, 8, "Was it?"),                                             # voice 1
                    (20, 24.5, "Get out of here!"), (30, 35, "We drove for an hour."),
                    (100, 106, "Then we came home and slept.")])
    OF = [0, 0, 1, 0, 0, 0]

    def spans(self, near=0.0, avoid=(), never=()):
        return [(s["a"], s["b"]) for s in rv.samples(self.TALK, self.OF, 0, near, avoid, never)]

    def test_a_few_seconds_of_one_person_talking_calmly(self):
        got = self.spans()
        self.assertEqual(got[0], (0, 6))                 # two lines running, and nobody else in them
        self.assertNotIn((20, 24.5), got)                # shouted
        self.assertTrue(all(b - a <= rv.SAMPLE_S[1] for a, b in got))

    def test_near_the_line_comes_first(self):
        self.assertEqual(self.spans(near=95.0)[0], (100, 106))

    def test_what_does_not_sound_like_them_is_not_theirs(self):
        like = {0: .9, 1: .9, 3: .9, 4: rv.THEIRS - .01, 5: .6}
        got = [(s["a"], s["b"]) for s in rv.samples(self.TALK, self.OF, 0, 0.0, [], [], lambda rows: like[rows[0]])]
        self.assertEqual(got, [(0, 6), (100, 106)])

    def test_a_filtered_scene_is_the_last_place_to_look(self):
        self.assertEqual(self.spans(avoid=[(0, 40)])[0], (100, 106))
        self.assertIn((0, 6), self.spans(avoid=[(0, 40)]))

    def test_nothing_from_the_time_of_a_swear_word_is_in_one(self):
        # The user's rule, 2026-12-27.
        got = self.spans(never=[(3.05, 3.15)])
        self.assertTrue(got)
        self.assertFalse([s for s in got if s[0] < 3.15 and s[1] > 3.05])


class PaceTests(unittest.TestCase):
    def test_a_line_takes_as_long_as_that_person_would(self):
        slow = rv.seconds_for("It was a quiet evening.", 9.0, 60.0)
        fast = rv.seconds_for("It was a quiet evening.", 18.0, 60.0)
        self.assertAlmostEqual(slow, 2 * fast, places=2)

    def test_a_line_with_a_little_too_little_room_is_said_faster_and_no_more_than_that(self):
        want = rv.seconds_for("It was a quiet evening.", 15.0, 60.0)
        self.assertAlmostEqual(rv.seconds_for("It was a quiet evening.", 15.0, want * .9), want * .9)
        self.assertIsNone(rv.seconds_for("It was a quiet evening.", 15.0, want * .5))

    def test_a_line_can_be_said_in_the_time_the_film_says_it_in(self):
        """Live-caught 2026-12-29 on Pulp Fiction: 29 letters in 1.96 s, the time the actor takes,
        were refused because the sample was of him talking slowly."""
        text = "Would you like it if I had a pot belly?"
        self.assertAlmostEqual(rv.seconds_for(text, 8.0, 1.96), 1.96)
        self.assertIsNone(rv.seconds_for(text, 8.0, 1.2))                 # 24 letters a second

    def test_one_word_still_has_time_to_be_said(self):
        self.assertGreaterEqual(rv.seconds_for("No.", 18.0, 60.0), rv.LEAST_S)


class FinishTests(unittest.TestCase):
    def test_the_quiet_round_a_line_goes_and_its_level_is_the_films(self):
        x = np.zeros(FILM * 2, np.float32)
        t = np.arange(FILM) / FILM
        x[FILM // 2:FILM * 3 // 2] = .5 * np.sin(2 * np.pi * 200 * t)
        y = rv.finish(x, .05)
        self.assertEqual(y.dtype, np.float32)
        self.assertLess(abs(len(y) / OUT - 1.0), .2)               # at 48 kHz, one second of it
        mid = y[len(y) // 4:len(y) * 3 // 4]
        self.assertAlmostEqual(float(np.sqrt((mid ** 2).mean())), .05, places=2)
        self.assertLess(abs(float(y[0])), 1e-3)
        self.assertLess(abs(float(y[-1])), 1e-3)

    def test_no_line_is_louder_than_a_film_can_be(self):
        x = np.zeros(FILM, np.float32)
        x[5000:15000] = .01
        x[9000] = 1.0
        self.assertLessEqual(np.abs(rv.finish(x, .4)).max(), rv.PEAK + 1e-6)

    def test_a_take_of_nothing_is_nothing(self):
        self.assertIsNone(rv.finish(np.zeros(FILM, np.float32), .1))


LETTERS = "abcdefghijklmnopqrstuvwxyz"
GOOD, NIGHT = "Good evening to you.", "And a good night."


class Stopped(BaseException):
    """An AI session took the worker's card: it is gone at once, and nothing in it hears of that."""


class Kit(object):
    """The models, made up. Every sentence is a pitch of its own, low for Ann and high for Bob, so
    what is "heard" in a sound and whose "voice" it is are read off the sound and nothing else."""

    def __init__(self, texts):
        self.pitch = dict((t, f) for f, t in texts.items())
        self.texts = texts
        self.asked, self.samples, self.printed = [], [], []
        self.garbled, self.strained, self.other = {}, set(), {}
        self.late, self.lasts = {}, None                    # the round a line first comes out in; `says` until a stop

    @staticmethod
    def pitch_of(x, rate):
        if not len(x) or np.abs(x).max() < 1e-4:
            return None
        return int(round(float(np.abs(np.fft.rfft(x, 4 * rate)).argmax()) / 4.0))

    def prints(self, sounds):
        self.printed.append(len(sounds))
        f = [self.pitch_of(x, 16000) for x in sounds]
        return [None if k is None else np.eye(4)[int(k > 280)] for k in f]

    def hear(self, sounds):
        heard = [self.texts.get(self.pitch_of(x, 16000), "") for x in sounds]
        return [self.garbled.get(t, t) for t in heard]

    def tag(self, x):
        p = np.zeros(527)
        p[0] = .9
        if self.texts.get(self.pitch_of(x, 16000)) in self.strained:
            p[rv.STRAINED[0]] = .9
        return p

    def lift(self, x):
        return x

    def say(self, sample, sample_text, text, seconds, seeds):
        if self.lasts is not None:
            if not self.lasts:
                raise Stopped()
            self.lasts -= 1
        self.asked.append(("ann" if self.pitch_of(sample, FILM) < 280 else "bob", text, seconds,
                           tuple(seeds)))
        self.samples.append((sample.copy(), sample_text))
        n = int(seconds * FILM)
        pitch = self.other.get(text, self.pitch[text]) if seeds[0] >= 1000 * self.late.get(text, 0) else 200
        x = .2 * np.sin(2 * np.pi * pitch * np.arange(n) / FILM)
        x[:n // 10] = x[-(n // 10):] = 0
        return np.stack([x] * len(seeds)).astype(np.float32)


class RunTests(unittest.TestCase):
    """A film of two tones talking, two lines of it behind a silent black screen."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        rows = []
        for i in range(24):                                 # two minutes, turn about, 4.5 s each
            rows.append((5.0 * i, 5.0 * i + 4.5, "Line number %s of the evening."
                         % LETTERS[i]))
        self.talk = talking(rows)
        self.texts = dict(((200 if i % 2 == 0 else 320) + i, r[2]) for i, r in enumerate(rows))
        self.texts.update({230: GOOD, 351: NIGHT})
        film = np.zeros(125 * FILM, np.float32)
        t = np.arange(int(4.5 * FILM)) / FILM
        for i, r in enumerate(rows):
            a = int(r[0] * FILM)
            film[a:a + len(t)] = .1 * np.sin(2 * np.pi * ((200 if i % 2 == 0 else 320) + i) * t)
        self.never = [[41.0, 42.0]]                        # a swear word in line 8 (ann's)
        film[41 * FILM:42 * FILM] = 0
        path = os.path.join(self.d, "film.s16")
        (film * 32767).astype("<i2").tofile(path)
        self.lines = [{"id": "v0001", "captions": ["say0001"], "text": GOOD,
                       "said": [60.0, 64.5], "lo": 60 * OUT, "hi": 65 * OUT},
                      {"id": "v0002", "captions": ["say0002"], "text": NIGHT,
                       "said": [65.0, 69.5], "lo": 65 * OUT, "hi": 70 * OUT}]
        self.spec = {"schema": 1, "key": "k", "film": path, "film_rate": FILM, "rate": OUT,
                     "lines": self.lines, "never": self.never, "avoid": [[60.0, 70.0]],
                     "talk": [t for i, t in enumerate(self.talk) if i != 8],
                     "sound": os.path.join(self.d, "voices.f32"), "out": os.path.join(self.d, "said.json")}
        self.kit = Kit(self.texts)

    def run_it(self, **k):
        return rv.run(self.spec, self.kit, **k)

    def test_each_line_in_the_voice_of_who_says_it(self):
        got = self.run_it()
        self.assertEqual([l["ok"] for l in got["lines"]], [True, True])
        self.assertEqual([(who, text) for who, text, _s, _x in self.kit.asked],
                         [("ann", GOOD), ("bob", NIGHT)])
        self.assertNotEqual(got["lines"][0]["who"], got["lines"][1]["who"])

    def test_a_line_is_not_learned_from_somebody_else_the_grouping_took_for_them(self):
        """20 lines of a man in bed came in the voice of an officer who had talked ten minutes before."""
        plain, talks = self.kit.prints, [10, 14]             # hers; the other even ones are the officer's
        def prints(sounds):
            f = [self.kit.pitch_of(x, 16000) for x in sounds]
            officer = np.array([.62, 0, .7846, 0])
            return [officer if k is not None and 200 <= k < 224 and k - 200 not in talks + [12] else v
                    for k, v in zip(f, plain(sounds))]
        self.kit.prints = prints
        with mock.patch.object(voiceprint, "ROUND_S", (12.0,)), mock.patch.object(voiceprint, "HERE_SAYS_S", 4.0):
            got = self.run_it()["lines"][0]
        self.assertTrue(got["ok"])
        self.assertIn(got["info"]["sample"][0] // 5.0, talks)
        self.assertGreater(got["info"]["theirs"], .9)

    def test_what_is_heard_in_the_sample_is_told(self):
        """The engine looks for a swear word nobody muted in it (voices.settle)."""
        got = self.run_it()["lines"][0]
        self.assertEqual(got["info"]["learned"], [self.kit.samples[0][1]])

    def test_what_a_refused_line_was_heard_as_is_told(self):
        """Each thing once: the first film rendered had three such lines, and nothing said why."""
        self.kit.garbled[NIGHT] = "And a good fight."
        got = self.run_it()["lines"]
        self.assertEqual((got[1]["ok"], got[1]["info"]["tried"]), (False, ["And a good fight."]))
        self.assertNotIn("tried", got[0]["info"])

    def test_a_refused_line_is_made_with_other_seeds(self):
        """The same ones give the same take (engine/voices.py's `refused`)."""
        self.spec["anew"] = {"v0002": 1}
        self.run_it()
        ann, bob = [set(a[3]) for a in self.kit.asked]
        self.assertEqual((min(ann), len(bob), ann & bob), (0, len(ann), set()))

    def test_the_sound_is_where_the_answer_says_and_in_its_time(self):
        got = self.run_it()
        x = np.fromfile(self.spec["sound"], "<f4")
        self.assertEqual(len(x), sum(l["hi"] - l["lo"] for l in got["lines"]))
        for l, u, tone in zip(got["lines"], self.lines, (230, 351)):
            self.assertTrue(u["lo"] <= l["lo"] < l["hi"] <= u["hi"])
            part = x[l["offset"]:l["offset"] + l["hi"] - l["lo"]]
            spec = np.abs(np.fft.rfft(part, OUT))
            self.assertLess(abs(int(spec.argmax()) - tone), 5)
            # As loud as that voice is in the film (.1 of a sine is .07 rms).
            mid = part[len(part) // 4:len(part) * 3 // 4]
            self.assertAlmostEqual(float(np.sqrt((mid ** 2).mean())), .0707, places=2)

    def test_a_line_the_film_goes_on_from_ends_there(self):
        """The first half of a sentence, and the film has the other: no gap between them."""
        self.lines[0]["late"] = True
        a, b = self.run_it()["lines"]
        self.assertEqual((a["hi"], b["lo"]), (65 * OUT, 65 * OUT))
        self.assertGreater(a["lo"], 60 * OUT)

    def long_mute(self, tone, listen=True, kind="long"):
        """Line 13 (bob's) wholly inside a mute, and what the voiceprint may listen to there: a tone that
        is nowhere else. What every other model is given is looked through for it."""
        self.never.append([64.8, 70.0])
        film = np.fromfile(self.spec["film"], "<i2")
        film[int(64.8 * FILM):70 * FILM] = 0
        film.tofile(self.spec["film"])
        who = np.zeros(len(film), np.float32)
        who[:] = .1 * np.sin(2 * np.pi * 300 * np.arange(len(film)) / FILM)    # what the worker must not use
        a, b = int(65.2 * FILM), int(68 * FILM)
        who[a:b] = .1 * np.sin(2 * np.pi * tone * np.arange(b - a) / FILM) if tone else 0
        path = os.path.join(self.d, "who.s16")
        (who * 32767).astype("<i2").tofile(path)
        self.lines[1]["kind"] = kind
        self.spec["talk"] = [t for t in self.spec["talk"] if t["a"] != 65.0]
        if listen:
            self.spec.update(listen=[[65.2, 68.0]], listen_to=path)
        given = []
        for name in ("hear", "tag", "lift", "say"):
            def call(first, *more, fn=getattr(self.kit, name), rate=16000 if name in ("hear", "tag") else FILM):
                given.extend((x, rate) for x in (first if isinstance(first, list) else [first]))
                return fn(first, *more)
            setattr(self.kit, name, call)
        got = self.run_it()["lines"][1]
        self.assertTrue(given)
        self.assertEqual([1 for x, rate in given if self.kit.pitch_of(x, rate) in (tone, 300)], [])
        return got

    def test_who_speaks_inside_a_long_mute_is_told_by_the_voiceprint(self):
        got = self.long_mute(333)
        self.assertEqual((got["ok"], self.kit.asked[-1][0], self.kit.asked[-1][1]), (True, "bob", NIGHT))
        a, b = got["info"]["sample"]
        self.assertFalse(any(a < q and b > p for p, q in self.never))

    def test_without_it_nobody_is_known_there(self):
        self.assertEqual(self.long_mute(333, listen=False)["why"], rv.NOBODY)

    def test_where_nothing_is_heard_there_nobody_speaks(self):
        self.assertEqual(self.long_mute(0)["why"], rv.NOBODY)

    def test_where_the_voiceprint_is_not_sure_nobody_speaks(self):
        was = self.kit.prints
        self.kit.prints = lambda sounds: [np.array([.6, .6, .5, .2]) if self.kit.pitch_of(x, 16000) == 333 else p
                                          for x, p in zip(sounds, was(sounds))]
        self.assertEqual(self.long_mute(333)["why"], rv.NOBODY)

    def test_a_line_of_a_black_screen_is_not_listened_to_there(self):
        self.assertEqual(self.long_mute(333, kind=None)["why"], rv.NOBODY)

    def test_a_line_is_as_loud_as_its_speaker_usually_is(self):
        """Not as its sample is. Live-caught 2026-12-29: one of two people in a bed was 6 dB under the
        other, for a sample that was murmured; over the film they are 3 dB apart."""
        film = np.fromfile(self.spec["film"], "<i2")
        for i in (10, 14):                                     # her lines nearest to it
            film[int(5.0 * i * FILM):int(5.0 * i + 4.5) * FILM] //= 4
        film.tofile(self.spec["film"])
        got = self.run_it()["lines"][0]
        self.assertIn(got["info"]["sample"][0] // 5.0, (10.0, 14.0))
        x = np.fromfile(self.spec["sound"], "<f4")[got["offset"]:][:got["hi"] - got["lo"]]
        mid = x[len(x) // 4:len(x) * 3 // 4]
        self.assertAlmostEqual(float(np.sqrt((mid ** 2).mean())), .0707, places=2)

    def test_a_take_that_fills_its_time_is_not_a_hair_too_long(self):
        """The model makes sound in steps of 256 samples, to the nearest: a line asked for in all
        the time it has came back up to 5 ms over it, and was refused (2026-12-29)."""
        self.lines[0]["hi"] = self.lines[0]["lo"] + int(1.303 * OUT)

        def full(sample, sample_text, text, seconds, seeds):
            n = int(np.ceil(seconds * FILM / 256.0)) * 256
            x = .2 * np.sin(2 * np.pi * self.kit.pitch[text] * np.arange(n) / FILM)
            return np.stack([x] * len(seeds)).astype(np.float32)
        with mock.patch.object(self.kit, "say", side_effect=full):
            got = self.run_it()["lines"][0]
        self.assertEqual((got["ok"], got["why"]), (True, ""))

    def test_who_says_a_line_is_heard_in_what_is_left_of_it(self):
        """Live-caught 2026-12-29: a swear word took 2.6 s of a 2.8 s line, and the silence in its
        place was held against the voices of the film: it was given to nobody's."""
        self.spec["never"] = self.never + [[61.0, 64.0]]
        with mock.patch.object(self.kit, "prints", side_effect=self.kit.prints) as prints:
            self.run_it()
        lengths = [len(x) / 16000.0 for x in prints.call_args_list[1][0][0]]
        self.assertAlmostEqual(lengths[0], 1.5, places=2)
        self.assertAlmostEqual(lengths[1], 4.5, places=2)

    def test_a_line_a_swear_word_took_all_of_loses_that_line_alone(self):
        """No sound at all is left of it, and the resampler died of that: the film would have had
        no voices (caught in a measurement, 2026-12-29)."""
        self.spec["never"] = self.never + [[59.0, 64.9]]
        self.spec["talk"].append({"a": 41.1, "b": 41.8, "text": "One."})
        got = self.run_it()["lines"]
        self.assertEqual([l["ok"] for l in got], [False, True])
        self.assertEqual(got[0]["why"], rv.NOBODY)

    def test_a_line_that_breaks_the_model_costs_that_line_alone(self):
        real = self.kit.say

        def breaks(sample, sample_text, text, seconds, seeds):
            if text == GOOD:
                raise RuntimeError("it broke")
            return real(sample, sample_text, text, seconds, seeds)
        with mock.patch.object(self.kit, "say", side_effect=breaks):
            got = self.run_it()["lines"]
        self.assertEqual([l["ok"] for l in got], [False, True])
        self.assertIn("it broke", got[0]["why"])

    def test_a_card_with_no_room_left_is_not_a_lines_fault(self):
        """The engine asks again, and what was made by then is kept."""
        with mock.patch.object(self.kit, "say", side_effect=RuntimeError("CUDA out of memory.")):
            with self.assertRaises(RuntimeError):
                self.run_it()

    def test_no_sample_touches_a_swear_word_or_the_filtered_scene(self):
        self.run_it()
        for (x, text) in self.kit.samples:
            self.assertTrue(np.abs(x).max() > 0)
            self.assertNotIn(self.talk[8]["text"], text)
            self.assertNotIn(self.talk[12]["text"], text)
            self.assertNotIn(self.talk[13]["text"], text)

    def test_the_wrong_words_every_time_is_no_line(self):
        self.kit.garbled[GOOD] = "Had some pie. " + GOOD
        got = self.run_it()
        self.assertEqual([l["ok"] for l in got["lines"]], [False, True])
        self.assertIn("words", got["lines"][0]["why"])
        self.assertGreater(len([a for a in self.kit.asked if a[1] == GOOD]), 1)
        self.assertEqual(got["lines"][1]["offset"], 0)

    def test_somebody_elses_voice_is_no_line(self):
        self.kit.other[GOOD], self.kit.texts[345] = 345, GOOD       # the right words, by Bob
        got = self.run_it()
        self.assertFalse(got["lines"][0]["ok"])
        self.assertIn("voice", got["lines"][0]["why"])

    def test_a_strained_line_is_no_line(self):
        # Nothing sexual in the way it is said (the user's rule, 2026-12-28).
        self.kit.strained.add(GOOD)
        got = self.run_it()
        self.assertFalse(got["lines"][0]["ok"])
        self.assertIn("calm", got["lines"][0]["why"])

    def test_a_line_said_by_nobody_known_keeps_its_caption(self):
        self.lines[0]["said"] = [121.0, 124.0]             # silence: no telling who
        got = dict((l["id"], l) for l in self.run_it()["lines"])
        self.assertEqual((got["v0001"]["ok"], got["v0002"]["ok"]), (False, True))
        self.assertIn("who", got["v0001"]["why"])

    def test_the_talk_round_a_line_may_tell_who_says_it(self):
        """What is heard of it is not enough for the voiceprint alone: the talk is asked with it (whosays.py)."""
        asked, real = [], rv.voiceprint.Cast.whose

        def whose(cast, v, a, b, **k):
            got = real(cast, v, a, b, **k)
            return (got[0], .9, .05) if a == 60.0 else got

        def who(talk, a, b, piece=None):
            asked.append((a, b, None if piece is None else round(piece[1], 2), len(talk.turns)))
            return self.chance and (1, self.chance)
        self.spec["turns"] = [dict(t, begin=t["a"], end=t["b"], cap=n, of=1, dash=False, near=False)
                              for n, t in enumerate(self.talk)]
        for self.chance, ok in ((.95, True), (.85, False), (None, False)):
            with mock.patch.object(rv.voiceprint.Cast, "whose", whose), mock.patch.object(rv.whosays.Talk, "who", who):
                got = self.run_it()["lines"][0]
            self.assertEqual((got["ok"], got["why"], got["info"]["who"]), (ok, "" if ok else rv.NOBODY, [0.0, 0.0, .95] if ok else [.9, .05]))
            os.remove(self.spec["out"])
            os.remove(self.spec["sound"])
        self.assertEqual(asked[0], (60.0, 64.5, 4.5, 24))

    def test_the_talk_is_listened_to_outside_its_mutes_and_nothing_twice(self):
        given, real, prints = [], rv.voiceprint.Cast.whose, self.kit.prints

        def whose(cast, v, a, b, **k):
            got = real(cast, v, a, b, **k)
            return (got[0], .9, .05) if a == 60.0 else got

        def heard(sounds):
            given.append([round(len(x) / 16000.0, 1) for x in sounds])
            return prints(sounds)
        self.kit.prints = heard
        self.spec["turns"] = [dict(t, begin=t["a"], end=t["b"], cap=n, of=1, dash=False, near=n == 8)
                              for n, t in enumerate(self.talk)]
        with mock.patch.object(rv.voiceprint.Cast, "whose", whose):
            self.run_it()
        self.assertEqual((len(given[0]), given[1], given[2]), (23, [4.5, 4.5], [3.5]))    # the talk, the two lines, line 8

    def test_a_guess_at_who_says_a_line_does_not_speak(self):
        """Live-caught 2026-12-29: one word of a woman's was said by the man she was talking to."""
        real = rv.voiceprint.Cast.whose
        for like, by, sure in ((.9, .05, False), (.2, .2, False), (.9, .3, True)):
            def whose(cast, v, a, b, **k):
                got = real(cast, v, a, b, **k)
                return (got[0], like, by) if a == 60.0 else got
            with mock.patch.object(rv.voiceprint.Cast, "whose", whose):
                got = self.run_it()["lines"][0]
            self.assertEqual((got["ok"], got["why"]), (sure, "" if sure else rv.NOBODY))
            self.assertEqual(got["info"]["who"], [like, by])        # what it was, for reading
            os.remove(self.spec["out"])
            os.remove(self.spec["sound"])

    def test_a_run_that_was_stopped_goes_on_from_there(self):
        whole = self.run_it()
        with open(self.spec["sound"], "rb") as f:
            sound = f.read()
        first = dict(whole, lines=whole["lines"][:1])
        n = 4 * (first["lines"][0]["hi"] - first["lines"][0]["lo"])
        with open(self.spec["out"], "w") as f:
            json.dump(first, f)
        with open(self.spec["sound"], "wb") as f:
            f.write(sound[:n] + b"\0" * 400)               # cut off in the middle of the second
        self.kit = Kit(self.texts)
        again = self.run_it()
        self.assertEqual([a[1] for a in self.kit.asked], [NIGHT])
        self.assertEqual(again, whole)
        with open(self.spec["sound"], "rb") as f:
            self.assertEqual(f.read(), sound)

    def stopped_and_asked_again(self, says=1):
        """The answer of as many workers as it takes, each stopped after `says` lines were said once, and
        what all of them were asked."""
        asked, kit = [], self.kit
        for _ in range(20):
            self.kit = Kit(self.texts)
            self.kit.garbled, self.kit.late, self.kit.lasts = kit.garbled, kit.late, says
            try:
                got = self.run_it()
            except Stopped:
                got = None
            asked += self.kit.asked
            if got:
                return got, asked
        self.fail("it never got to its end")

    def test_a_worker_stopped_after_every_round_makes_the_same_and_nothing_twice(self):
        """An AI session took a whole batch of eight lines with it, and sessions a minute apart stopped the
        voices of a film for good (2026-12-29)."""
        for garbled in ({}, {NIGHT: "And a good fight."}):
            self.kit = Kit(self.texts)
            self.kit.late, self.kit.garbled = {GOOD: 2, NIGHT: 1}, garbled
            whole, once = self.run_it(), self.kit.asked
            with open(self.spec["sound"], "rb") as f:
                sound = f.read()
            os.remove(self.spec["out"])
            got, asked = self.stopped_and_asked_again()
            self.assertEqual((got, asked), (whole, once))
            with open(self.spec["sound"], "rb") as f:
                self.assertEqual(f.read(), sound)
            with open(self.spec["out"]) as f:
                self.assertEqual(json.load(f), whole)       # nothing of what was open is left in it
            os.remove(self.spec["out"])

    def test_each_line_is_on_the_disk_before_the_next_is_begun(self):
        said, real = [], self.kit.say

        def say(*a):
            with contextlib.suppress(OSError):
                with open(self.spec["out"]) as f:
                    said.append([l["id"] for l in json.load(f)["lines"]])
            return real(*a)
        self.kit.say = say
        self.run_it()
        self.assertEqual(said[-1], ["v0001"])

    def test_the_prints_of_the_film_are_made_once(self):
        """42 s for the 1,888 lines of a long film, again for every worker."""
        self.spec["prints"] = os.path.join(self.d, "prints.npz")
        whole = self.run_it()
        of, once = len(self.spec["talk"]), list(self.kit.printed)
        self.assertEqual(once[0], of)

        def again(**more):
            os.remove(self.spec["out"])
            self.spec.update(more)
            self.kit = Kit(self.texts)
            return self.run_it(), sum(self.kit.printed) - sum(once[1:])
        self.assertEqual(again(), (whole, 0))
        self.assertEqual(again(key="another")[1], of)
        with open(self.spec["prints"], "wb") as f:
            f.write(b"PK not one")
        self.assertEqual(again()[1], of)
        with mock.patch.object(rv, "PRINTS_AT_ONCE", 10):   # stopped in the middle of them
            os.remove(self.spec["prints"])
            os.remove(self.spec["out"])
            self.kit = Kit(self.texts)
            real, calls = self.kit.prints, []

            def prints(sounds):
                if len(calls) == 2:
                    raise Stopped()
                calls.append(len(sounds))
                return real(sounds)
            self.kit.prints = prints
            with self.assertRaises(Stopped):
                self.run_it()
            self.kit = Kit(self.texts)
            got = self.run_it()
        self.assertEqual((calls, self.kit.printed[0]), ([10, 10], of - 20))
        self.assertEqual(got["lines"], whole["lines"])

    def test_an_answer_to_another_question_is_not_gone_on_from(self):
        whole = self.run_it()
        with open(self.spec["out"], "w") as f:
            json.dump(dict(whole, key="another"), f)
        self.kit = Kit(self.texts)
        self.assertEqual(self.run_it(), whole)
        self.assertEqual(len(self.kit.asked), 2)

    def test_it_says_how_far_it_has_got(self):
        seen = []
        self.run_it(on_progress=lambda n, t: seen.append((n, t)))
        self.assertEqual(seen[-1], (2, 2))


SAYS = """load_backend: loaded BLAS backend from /opt/libggml-blas.so
ggml_vulkan: Found 2 Vulkan devices:
ggml_vulkan: 0 = AMD Ryzen Z1 Extreme (RADV PHOENIX) (radv) | uma: 1 | fp16: dot2
ggml_vulkan: 1 = NVIDIA GeForce RTX 3080 Laptop GPU (NVIDIA) | uma: 0 | fp16: 1
"""


class ListensOnTests(unittest.TestCase):
    """Whisper takes the first card it finds, on the Ally the small one in the processor: 24 lines
    took it 28 s there and 6.7 s on the card the voices are made on (2026-12-29)."""
    CARD = "NVIDIA GeForce RTX 3080 Laptop GPU"

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def test_the_card_is_found_by_its_name(self):
        self.assertEqual(rv.card_number(SAYS, self.CARD), 1)
        self.assertEqual(rv.card_number(SAYS, "AMD Ryzen Z1 Extreme"), 0)

    def test_a_card_that_is_not_there_is_not_guessed(self):
        self.assertIsNone(rv.card_number(SAYS, "NVIDIA GeForce RTX 3080"))
        self.assertIsNone(rv.card_number(SAYS, ""))
        self.assertIsNone(rv.card_number("", self.CARD))
        self.assertIsNone(rv.card_number(SAYS.replace("ggml_vulkan: 1", "ggml_vulkan: x"), self.CARD))

    def kit(self, says=SAYS, name=CARD, fails=False):
        """The real kit with a whisper that hears which card it was sent to."""
        path = os.path.join(self.d, "whisper")
        with open(path, "w") as f:
            f.write("""#!/bin/sh
if [ "$1" = "--help" ]; then echo asked >> %s/asked; cat >&2 <<'END'
%sEND
exit %d; fi
for a in "$@"; do case "$a" in *.wav)
printf '{"transcription": [{"text": "card %%s"}]}' "$GGML_VK_VISIBLE_DEVICES" > "$a.json";; esac; done
""" % (self.d, says, int(fails)))
        os.chmod(path, 0o755)
        kit = rv.Kit.__new__(rv.Kit)
        kit.spec, kit.child = {"work": self.d, "whisper": path, "whisper_model": "m"}, None
        kit.card, kit.env = name, None
        return kit

    def test_the_lines_are_heard_on_the_card_the_voices_are_made_on(self):
        kit = self.kit()
        self.assertEqual(kit.hear([np.ones(1600)] * 2), ["card 1", "card 1"])
        self.assertEqual(kit.hear([np.ones(1600)]), ["card 1"])
        with open(os.path.join(self.d, "asked")) as f:
            self.assertEqual(f.read(), "asked\n")

    def test_a_listener_without_room_on_the_card_is_the_engines_to_ask_again(self):
        """It says so in the middle of a page of other things, and every line was given up for it."""
        for says, full in (("ggml_vulkan: Device memory allocation of size 99 failed.", True),
                           ("vk::Device::allocateMemory: ErrorOutOfDeviceMemory", True),
                           ("CUDA out of memory", True), ("failed to read the file", False)):
            kit = self.kit()
            with open(os.path.join(self.d, "whisper"), "w") as f:
                f.write("#!/bin/sh\necho '%s' >&2\nfor i in 1 2 3 4 5 6 7 8 9; do echo 'and then a line about "
                        "something else entirely' >&2; done\nexit 3\n" % says)
            with self.assertRaises(RuntimeError) as e:
                kit.hear([np.ones(1600)])
            self.assertEqual("out of memory" in str(e.exception), full, says)

    def test_and_as_ever_where_it_cannot_be_told(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("GGML_VK_VISIBLE_DEVICES", None)
            for k in ({"says": ""}, {"name": None}, {"name": "another"}):
                self.assertEqual(self.kit(**k).hear([np.ones(1600)]), ["card"], k)
            os.environ["GGML_VK_VISIBLE_DEVICES"] = "7"           # somebody has said which
            self.assertEqual(self.kit().hear([np.ones(1600)]), ["card 7"])


if __name__ == "__main__":
    unittest.main()
