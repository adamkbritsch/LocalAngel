"""The words of a film that nobody marked: kept a film, muted at every Start (unmarked.py)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import asr
import lexicon
import pass1
import subtitles
import unmarked
import versions

LX = lexicon.Lexicon()
FP = "123-abc"


def W(text, a, b, **more):
    return dict({"text": text, "start_cs": a, "end_cs": b, "mark_cs": b, "prob": 0.9}, **more)


def row(word="shit", a=844.3, b=844.65, by="heard on the couch"):
    return {"word": word, "from": a, "to": b, "by": by}


class FileTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def test_a_film_with_no_file_has_none(self):
        self.assertEqual(unmarked.load(FP, LX, self.d), ([], None))

    def test_what_is_added_is_read_again_in_the_films_order(self):
        unmarked.add(FP, "Film (2011).mkv", row(), LX, self.d)
        unmarked.add(FP, "Film (2011).mkv", row("hell", 12.0, 12.4, "the last listen"), LX, self.d)
        rows, why = unmarked.load(FP, LX, self.d)
        self.assertIsNone(why)
        self.assertEqual([(r["word"], r["from"], r["to"], r["by"]) for r in rows],
                         [("hell", 12.0, 12.4, "the last listen"), ("shit", 844.3, 844.65, "heard on the couch")])
        self.assertEqual(os.listdir(self.d), [FP + ".json"])

    def test_the_same_place_twice_is_one_entry(self):
        for a in (844.3, 844.2):
            unmarked.add(FP, "Film", row(a=a), LX, self.d)
        rows, _why = unmarked.load(FP, LX, self.d)
        self.assertEqual([r["from"] for r in rows], [844.2])

    def test_what_could_never_be_muted_is_not_taken(self):
        for bad in (row("table"), row("oh shit"), row(a=5.0, b=5.0), row(a=-1.0, b=1.0), row(a=5.0, b=45.0),
                    row(a="x"), row(a=float("nan")), row(by="")):
            with self.assertRaises(ValueError, msg=bad):
                unmarked.add(FP, "Film", bad, LX, self.d)
        self.assertEqual(os.listdir(self.d), [])

    def test_a_file_that_cannot_be_read_says_so(self):
        """Taken for an empty one, the film would be made with the word in it."""
        for text in ("{", "[]", '{"words": 3}', json.dumps({"words": [row("table")]}),
                     json.dumps({"words": [{"word": "shit"}]}), json.dumps({"words": ["shit"]})):
            with open(os.path.join(self.d, FP + ".json"), "w") as f:
                f.write(text)
            rows, why = unmarked.load(FP, LX, self.d)
            self.assertIsNone(rows, text)
            self.assertIn(FP + ".json", why)
            with self.assertRaises(ValueError):
                unmarked.add(FP, "Film", row(), LX, self.d)     # and nothing is written over it


class TranscriptTests(unittest.TestCase):
    def test_it_is_a_word_like_any_heard_one_with_its_own_edges(self):
        words = unmarked.put([W("Oh,", 84380, 84425), W("God", 84500, 84520)], [row()], LX)
        self.assertEqual([w["text"] for w in words], ["Oh,", "shit", "God"])
        self.assertEqual(asr.mute_span_cs(words[1]),
                         (84430 - asr.PLACED_BEFORE_CS, 84465 + asr.PLACED_AFTER_CS))
        flagged = lambda tier: [r[1]["text"] for r in subtitles.flagged_with_sources(words, None, LX, tier)]
        self.assertIn("shit", flagged("G"))
        self.assertIn("shit", flagged("PG"))
        self.assertNotIn("shit", flagged("PG-13"))

    def test_a_word_this_start_heard_itself_is_not_there_twice(self):
        words = unmarked.put([W("Shit!", 84440, 84470)], [row()], LX)
        self.assertEqual([(w["text"], w["start_cs"], w["end_cs"]) for w in words], [("Shit!", 84430, 84470)])
        self.assertTrue(words[0]["placed"])
        other = unmarked.put([W("Shit!", 84700, 84730)], [row()], LX)
        self.assertEqual(len(other), 2)

    def test_the_words_it_is_given_stay_as_they_are(self):
        given = [W("Shit!", 84440, 84470)]
        unmarked.put(given, [row()], LX)
        self.assertEqual(given, [W("Shit!", 84440, 84470)])
        self.assertEqual(unmarked.put(None, [], LX), None)
        self.assertEqual([w["text"] for w in unmarked.put(None, [row()], LX)], ["shit"])


class ScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.src = os.path.join(cls.d, "Film (2011).mkv")
        subprocess.run([versions.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=4",
                        "-f", "lavfi", "-i", "sine=r=48000:d=4", "-c:v", "libx265", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error", "-c:a", "ac3",
                        cls.src], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d)

    def scan(self, words, listed, tier="PG"):
        out, state = tempfile.mkdtemp(dir=self.d), tempfile.mkdtemp(dir=self.d)
        fp = pass1.probe.fingerprint(self.src)
        if isinstance(listed, str):
            with open(os.path.join(state, fp + ".json"), "w") as f:
                f.write(listed)
        for r in listed if isinstance(listed, list) else []:
            unmarked.add(fp, "Film", r, LX, state)

        def heard(_wav, prefix, **_kw):
            if words is None:
                return None, "whisper exited -6"
            with open(prefix + ".json", "w") as f:
                f.write("{}")
            return words, "heard"
        with mock.patch.object(pass1.asr, "transcribe", side_effect=heard), \
                mock.patch.object(pass1.asr, "repair_loops", return_value=([dict(w) for w in words or []], {})), \
                mock.patch.object(pass1.wordplace, "place", return_value={"asked": 0, "placed": 0, "why": ""}), \
                mock.patch.object(unmarked, "DIR", state):
            return pass1.run(self.src, out_dir=out, tier=tier, skip_detect=True, skip_faces=True, use_vidangel=False)

    def cards(self, sm):
        return [(m["text"], m["start_frame"], m["end_frame"]) for m in sm["moments"] if m["category"] == "language"]

    def test_every_start_mutes_them(self):
        sm, report = self.scan([W("Hello", 50, 90)], [row(a=2.0, b=2.4)])
        self.assertIsNotNone(sm, report)
        self.assertEqual(self.cards(sm), [("shit", 43, 64)])
        self.assertEqual(report["stages"]["subtitles"]["unmarked"], 1)

    def test_without_a_transcript_too(self):
        sm, report = self.scan(None, [row(a=2.0, b=2.4)])
        self.assertIsNotNone(sm, report)
        self.assertEqual(self.cards(sm), [("shit", 43, 64)])

    def test_a_file_that_cannot_be_read_stops_the_film(self):
        sm, report = self.scan([W("Hello", 50, 90)], "{")
        self.assertIsNone(sm)
        self.assertIn("nobody marked", report["error"])
        self.assertNotIn("rejected", report)


if __name__ == "__main__":
    unittest.main()
