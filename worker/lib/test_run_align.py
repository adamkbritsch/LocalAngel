"""Where a known word is said (run_align.py): the search, on made-up letter scores."""
import json
import os
import tempfile
import unittest
import wave

import numpy as np

import run_align as ra

VOCAB = {"<pad>": 0, "<s>": 1, "</s>": 2, "<unk>": 3, "|": 4}
VOCAB.update((c, 5 + n) for n, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ'"))


def heard(text, step=2, quiet=3, total=None):
    """Log scores of a recogniser that is sure of `text`: each letter `step` frames, `quiet`
    empty ones round it all. "_" is an empty frame."""
    ids = [0] * quiet
    for ch in text.upper():
        ids += [0 if ch == "_" else VOCAB["|" if ch == " " else ch]] * step
    ids += [0] * (quiet if total is None else total - len(ids))
    p = np.full((len(ids), 32), 1e-4)
    p[np.arange(len(ids)), ids] = 0.99
    return np.log(p / p.sum(1, keepdims=True))


class LettersTests(unittest.TestCase):
    def test_words_become_letters_with_a_bar_between_them(self):
        ids, own = ra.letters(["Oh,", "it\u2019s"], VOCAB)
        self.assertEqual(ids, [VOCAB[c] for c in "OH|IT'S"])
        self.assertEqual(own, [0, 0, -1, 1, 1, 1, 1])

    def test_a_word_without_letters_can_sound_like_anything(self):
        ids, own = ra.letters(["at", "15"], VOCAB)
        self.assertEqual((ids[-1], own[-1]), (ra.ANY, 1))


class AlignTests(unittest.TestCase):
    def at(self, lp, words):
        return ra.align(lp, *ra.letters(words, VOCAB), n=len(words))

    def test_each_word_is_put_where_its_letters_are(self):
        got = self.at(heard("get the hell out"), ["Get", "the", "hell", "out"])
        # 3 quiet frames, then two frames a letter and a bar: "hell" is letters 8 to 12.
        self.assertEqual(got[2][:2], (3 + 16, 3 + 24))
        self.assertGreater(got[2][2], -0.1)

    def test_a_letter_said_twice_needs_a_gap_between(self):
        got = self.at(heard("a_l_l"), ["all"])
        self.assertEqual(got[0][:2], (3, 13))

    def test_other_speech_round_the_words_is_passed_over(self):
        got = self.at(heard("no way get the hell out right now"), ["the", "hell"])
        self.assertEqual(got[1][:2], (3 + 2 * 15, 3 + 2 * 19))

    def test_a_word_that_is_not_there_scores_badly(self):
        there = self.at(heard("what a lovely day"), ["lovely"])[0][2]
        absent = self.at(heard("what a lovely day"), ["fuck"])[0][2]
        self.assertGreater(there, -0.5)
        self.assertLess(absent, -4)

    def test_more_letters_than_frames_has_no_answer(self):
        self.assertIsNone(self.at(heard("a", quiet=0), ["motherfucker"]))


class WorkerTests(unittest.TestCase):
    def test_a_take_gets_every_letters_time_too(self):
        """A finished take of new speech, in a file of its own, at the voices' 48 kHz: a video step
        needs to know when the lips close (docs/NEW-AUDIO.md)."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp)
        wav, seen = os.path.join(tmp, "take.wav"), []
        t = np.arange(48000 * 2) / 48000.0
        x = 0.4 * np.sin(2 * np.pi * 300 * t) + 0.4 * np.sin(2 * np.pi * 15700 * t)
        with wave.open(wav, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes((x * 32767).astype("<i2").tobytes())

        class Model(object):
            vocab = VOCAB

            def scores(self, x):
                seen.append(x)
                return heard("oh bob")
        kept = []
        rows = ra.run({"lines": [{"wav": wav, "lo": 0, "hi": 9, "words": ["Oh", "Bob!"]}]}, Model(),
                      lambda _m: None, kept)
        self.assertEqual(len(seen[0]), 32000)
        want = 0.4 * np.sin(2 * np.pi * 300 * np.arange(32000) / 16000.0)
        self.assertLess(np.abs(seen[0] - want)[200:-200].max(), 0.02)   # and nothing folded down
        self.assertEqual([len(r) for r in rows[0]], [3, 3])
        self.assertEqual([[c for c, _a, _b in w] for w in kept[0]], [["O", "H"], ["B", "O", "B"]])
        b = kept[0][1]
        self.assertEqual(b[0][1:], [round((3 + 6) * ra.FRAME_S, 3), round((3 + 8) * ra.FRAME_S, 3)])
        self.assertEqual((b[0][1], b[-1][2]), tuple(rows[0][1][:2]))

    def test_answers_are_seconds_of_the_film_one_row_a_line(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp)
        wav = os.path.join(tmp, "a.wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            w.writeframes(np.zeros(16000 * 20, np.int16).tobytes())
        seen = []

        class Model(object):
            vocab = VOCAB

            def scores(self, x):
                seen.append(len(x))
                return heard("oh hell no")
        spec = {"wav": wav, "lines": [{"lo": 10.0, "hi": 12.0, "words": ["Oh", "hell", "no"]},
                                      {"lo": 19.0, "hi": 25.0, "words": ["hell"]},
                                      {"lo": 30.0, "hi": 31.0, "words": ["hell"]}]}
        told = []
        rows = ra.run(spec, Model(), told.append)
        self.assertEqual(seen, [32000, 16000], "past the end of the sound there is nothing to ask")
        self.assertEqual([len(r or []) for r in rows], [3, 1, 0])
        a, b, _score = rows[0][1]
        self.assertAlmostEqual(a, 10.0 + (3 + 6) * ra.FRAME_S)
        self.assertAlmostEqual(b, 10.0 + (3 + 14) * ra.FRAME_S)
        self.assertEqual(told[-1], "PROGRESS 3/3")
        json.dumps(rows)


if __name__ == "__main__":
    unittest.main()
