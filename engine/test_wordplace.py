"""Where a listed word is said, to a few hundredths (wordplace.py)."""
import array
import json
import os
import shutil
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import asr
import lexicon
import procs
import wordplace


def word(text, mark, start=None, **more):
    """As asr.words_from_tokens makes one: whisper's mark is near the word's end."""
    return dict({"text": text, "start_cs": float(mark - 40 if start is None else start),
                 "end_cs": float(mark + 5), "mark_cs": float(mark), "prob": 0.9}, **more)


LINE = [word("What", 100), word("the", 130), word("hell", 170), word("is", 200), word("that?", 240)]


class AskTests(unittest.TestCase):
    def setUp(self):
        self.lx = lexicon.load(None)[0]

    def test_only_lines_with_a_listed_word_are_asked_about(self):
        words = LINE + [word("Nothing", 5000), word("here.", 5060)]
        lines, which = wordplace.ask(words, self.lx)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["words"], ["What", "the", "hell", "is", "that?"])
        self.assertEqual(which, [[(2, 2)]], "the word's place in the line, and in the film")
        self.assertLess(lines[0]["lo"], 0.6)
        self.assertGreater(lines[0]["hi"], 2.45)

    def test_words_close_together_share_a_line_and_far_ones_do_not(self):
        near = [word("damn", 100), word("it", 140), word("damn", 300)]
        self.assertEqual(len(wordplace.ask(near, self.lx)[0]), 1)
        far = [word("damn", 100), word("damn", 9000)]
        self.assertEqual(len(wordplace.ask(far, self.lx)[0]), 2)

    def test_a_long_run_of_them_is_split(self):
        words = [word("damn", 100 + 200 * n) for n in range(60)]
        lines, which = wordplace.ask(words, self.lx)
        self.assertTrue(all(q["hi"] - q["lo"] <= 30 for q in lines))
        self.assertEqual(sorted(i for row in which for _k, i in row), list(range(60)))

    def test_the_words_somebody_names_are_asked_about_as_well(self):
        words = [word("He", 100), word("was", 140), word("naked", 180)]
        self.assertEqual(wordplace.ask(words, self.lx), ([], []))
        self.assertEqual(wordplace.ask(words, self.lx, also={2})[1], [[(2, 2)]])

    def test_a_word_whisper_did_not_mark_is_not_asked_about(self):
        words = [dict(word("damn", 100), mark_cs=None)]
        del words[0]["mark_cs"]
        self.assertEqual(wordplace.ask(words, self.lx), ([], []))


class SoundBeforeTests(unittest.TestCase):
    """Pulp Fiction 1:28:03: the first word after four seconds without one, loud from 0.46 s before the
    edge the aligner gave, and 0.26 s of it audible."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.wav = os.path.join(self.dir, "a.wav")

    def _sound(self, loud, quiet=60, level=6000):
        """Eight seconds at 16 kHz, `quiet` but for the stretches `loud` (seconds)."""
        x = [quiet if n % 2 else -quiet for n in range(8 * 16000)]
        for a, b in loud:
            for n in range(int(a * 16000), int(b * 16000)):
                x[n] = level if n % 2 else -level
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(array.array("h", x).tobytes())

    def test_after_a_pause_the_word_begins_where_its_sound_does(self):
        self._sound([(3.0, 4.0)])
        self.assertAlmostEqual(wordplace.sound_begins(self.wav, 340, 360, 100), 300, delta=3)

    def test_sound_that_never_begins_says_nothing(self):
        """The end of the word before it, or music."""
        self._sound([(1.0, 4.0)])
        self.assertIsNone(wordplace.sound_begins(self.wav, 340, 360, 100))

    def test_quiet_before_it_leaves_it_where_it_is(self):
        self._sound([(3.4, 4.0)])
        self.assertIsNone(wordplace.sound_begins(self.wav, 340, 360, 100))

    def test_a_word_right_behind_another_is_not_asked(self):
        self._sound([(3.0, 4.0)])
        self.assertIsNone(wordplace.sound_begins(self.wav, 340, 360, 305))

    def test_the_film_is_placed_with_it(self):
        self._sound([(3.0, 4.0)])
        open(os.path.join(self.dir, wordplace.WEIGHTS), "w").close()

        def listen(cmd, **_more):
            with open(cmd[cmd.index("--out") + 1], "w") as f:
                json.dump({"schema": 1, "lines": [[[1.0, 1.2, -.1], [3.4, 3.6, -.1], [3.7, 3.9, -.1]]]}, f)
            return procs.Result(0, "", "")
        words = [word("Bye.", 120), word("Shit,", 360), word("all", 390)]
        wordplace.place(words, lexicon.load(None)[0], self.wav, self.dir, model=self.dir, listen=listen)
        self.assertAlmostEqual(words[1]["start_cs"], 300, delta=3)
        self.assertEqual((words[1]["end_cs"], words[1]["placed"]), (360.0, True))

    def test_no_sound_file_no_answer(self):
        self.assertIsNone(wordplace.sound_begins(os.path.join(self.dir, "none.wav"), 340, 360, 100))


class MarkedWordTests(unittest.TestCase):
    """Words that are the marked one only in a slot VidAngel marks (slotfit.ONLY_WHERE_MARKED) are on
    no list, and are muted all the same: they need their edges as much."""

    def test_they_are_looked_for_too(self):
        lx = lexicon.load(None)[0]
        words = [word("Go", 100), word("home,", 140), word("jerk", 180), word("off,", 210),
                 word("any", 1500), word("slope's", 1560), word("off", 3000)]
        _lines, which = wordplace.ask(words, lx)
        self.assertEqual([[i for _k, i in g] for g in which], [[2, 3], [5]])


class BelieveTests(unittest.TestCase):
    """MEASURED 2026-12-28 on words that stand alone in two films: under these four conditions at
    most 0.06 s of a word was left outside its mute."""

    def test_sure_and_agreeing_with_whisper(self):
        self.assertEqual(wordplace.believe(word("hell", 170), [1.38, 1.71, -0.4]), (138.0, 171.0))

    def test_unsure(self):
        self.assertIsNone(wordplace.believe(word("hell", 170), [1.38, 1.71, -2.4]))

    def test_seconds_away_from_whispers_own_mark(self):
        for a, b in ((4.0, 4.3), (0.7, 1.0), (1.85, 2.2)):
            self.assertIsNone(wordplace.believe(word("hell", 170), [a, b, -0.1]), (a, b))

    def test_far_too_long_for_a_word(self):
        self.assertIsNone(wordplace.believe(word("hell", 270), [1.0, 2.7, -0.1]))

    def test_no_answer(self):
        self.assertIsNone(wordplace.believe(word("hell", 170), None))


class PlaceTests(unittest.TestCase):
    def setUp(self):
        self.lx = lexicon.load(None)[0]
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        open(os.path.join(self.tmp, wordplace.WEIGHTS), "w").close()
        self.words = [dict(w) for w in LINE]

    def listen(self, lines=None, code=0, out="", write=True, aborted=False, said=()):
        def run(cmd, timeout=None, abort=None, on_stdout=None):
            self.cmd = cmd
            for line in said:
                on_stdout(line)
            if write:
                with open(cmd[cmd.index("--out") + 1], "w") as f:
                    json.dump({"schema": 1, "lines": lines}, f)
            return procs.Result(code, out, "", aborted=aborted)
        return run

    def place(self, **kw):
        return wordplace.place(self.words, self.lx, "a.wav", self.tmp, model=self.tmp,
                               listen=self.listen(**kw))

    GOT = [[[0.7, 0.9, -.1], [1.1, 1.2, -.1], [1.38, 1.71, -.4], [1.8, 1.9, -.1], [2.1, 2.4, -.1]]]

    def test_the_listed_word_gets_its_edges_and_the_others_keep_theirs(self):
        before = [dict(w) for w in self.words]
        said = self.place(lines=self.GOT)
        self.assertEqual((said["asked"], said["placed"]), (1, 1))
        hell = self.words[2]
        self.assertEqual((hell["start_cs"], hell["end_cs"], hell["placed"]), (138.0, 171.0, True))
        self.assertEqual(hell["mark_cs"], 170.0, "whisper's own mark stays for whoever compares")
        self.assertEqual([{k: v for k, v in w.items() if k != "exact_cs"}
                          for w in self.words[:2] + self.words[3:]], before[:2] + before[3:])
        with open(os.path.join(self.tmp, "ask.json")) as f:
            spec = json.load(f)
        self.assertEqual((spec["wav"], spec["model"]), ("a.wav", self.tmp))

    def test_the_words_beside_it_say_exactly_where_they_are_too(self):
        """For whoever puts a new word between them. Their own times stay whisper's: every rule
        that reads those was measured on them."""
        self.place(lines=self.GOT)
        self.assertEqual(self.words[1]["exact_cs"], [110.0, 120.0])
        self.assertNotIn("placed", self.words[1])
        self.assertNotIn("exact_cs", self.words[2])
        got = [[list(x) for x in self.GOT[0]]]
        got[0][1][2] = -5.0                                     # a guess
        self.words = [dict(w) for w in LINE]
        self.place(lines=got)
        self.assertNotIn("exact_cs", self.words[1])
        self.assertTrue(self.words[2]["placed"])

    def test_its_mute_is_the_word_with_the_margin_that_was_measured(self):
        self.place(lines=self.GOT)
        self.assertEqual(asr.mute_span_cs(self.words[2]), (118.0, 196.0))

    def test_whatever_goes_wrong_every_word_keeps_whispers_time(self):
        for kw in (dict(code=1, out="ERR no model", write=False), dict(lines=[None]), dict(lines=[]),
                   dict(lines=[[[1.0]]]), dict(lines=self.GOT, aborted=True, code=None)):
            self.words = [dict(w) for w in LINE]
            self.assertEqual(self.place(**kw)["placed"], 0, kw)
            self.assertEqual(self.words, LINE, kw)

    def times(self, takes, letters=None, **kw):
        listen = self.listen(**kw)

        def run(cmd, **more):
            r = listen(cmd, **more)
            out = cmd[cmd.index("--out") + 1]
            if letters is not None:
                with open(out) as f:
                    doc = json.load(f)
                with open(out, "w") as f:
                    json.dump(dict(doc, letters=letters), f)
            return r
        return wordplace.times(takes, self.tmp, model=self.tmp, listen=run)

    def test_a_finished_take_gets_the_time_of_every_word_and_letter(self):
        got, why = self.times([{"wav": "t0.wav", "text": "Oh, fudge!"}, {"wav": "t1.wav", "text": ""},
                               {"wav": "t2.wav", "text": "No."}],
                              lines=[[[0.1, 0.3, -.1], [0.4, 0.8, -.2]], None],
                              letters=[[[["O", 0.1, 0.16], ["H", 0.2, 0.3]], [["F", 0.4, 0.5]]], None])
        self.assertIsNone(why)
        self.assertEqual(got[0], [
            {"text": "Oh,", "start": 0.1, "end": 0.3, "score": -.1,
             "letters": [["O", 0.1, 0.16], ["H", 0.2, 0.3]]},
            {"text": "fudge!", "start": 0.4, "end": 0.8, "score": -.2, "letters": [["F", 0.4, 0.5]]}])
        self.assertEqual(got[1:], [None, None], "no text, and not found")
        with open(os.path.join(self.tmp, "ask.json")) as f:
            spec = json.load(f)
        self.assertEqual([(x["wav"], x["words"]) for x in spec["lines"]],
                         [("t0.wav", ["Oh,", "fudge!"]), ("t2.wav", ["No."])])
        self.assertTrue(spec["letters"])

    def test_takes_nobody_could_time_say_why(self):
        take = [{"wav": "t.wav", "text": "No."}]
        got, why = self.times(take, code=1, out="ERR no sound", write=False)
        self.assertEqual((got, why), ([None], "no sound"))
        os.remove(os.path.join(self.tmp, wordplace.WEIGHTS))
        got, why = self.times(take, lines=[None])
        self.assertEqual(got, [None])
        self.assertIn("fetch_aligner", why)
        self.assertEqual(self.times([]), ([], None))

    def test_an_answer_left_by_an_earlier_run_is_not_read_as_this_ones(self):
        self.place(lines=self.GOT)
        self.words = [dict(w) for w in LINE]
        said = self.place(write=False, code=1, out="PROGRESS 1/1\nERR the model is gone")
        self.assertEqual((said["placed"], said["why"]), (0, "the model is gone"))

    def test_it_says_how_far_it_has_got(self):
        told = []
        wordplace.place(self.words, self.lx, "a.wav", self.tmp, model=self.tmp,
                        listen=self.listen(lines=self.GOT, said=("PROGRESS 10/40", "a warning")),
                        on_progress=lambda d, t: told.append((d, t)))
        self.assertEqual(told, [(10, 40)])

    def test_without_the_model_nothing_is_started(self):
        def never(*a, **k):
            raise AssertionError("started")
        said = wordplace.place(self.words, self.lx, "a.wav", self.tmp, model="/no/such/folder",
                               listen=never)
        self.assertEqual(said["placed"], 0)
        self.assertIn("fetch_aligner", said["why"])

    def test_a_film_without_a_listed_word_starts_nothing(self):
        self.words = [word("Hello.", 100)]
        def never(*a, **k):
            raise AssertionError("started")
        self.assertEqual(wordplace.place(self.words, self.lx, "a.wav", self.tmp, model=self.tmp,
                                         listen=never)["asked"], 0)


if __name__ == "__main__":
    unittest.main()
