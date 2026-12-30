"""What a film's map was made from, and whether that is still what there is (scanmade.py)."""
import json
import os
import shutil
import tempfile
import unittest

import scanmade

HERE = os.path.dirname(os.path.abspath(scanmade.__file__))
WORKERS = os.path.join(os.path.dirname(HERE), "worker", "lib")


class MarkTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.words = os.path.join(self.dir, "lexicon.json")
        self.unmarked = os.path.join(self.dir, "unmarked")
        os.makedirs(self.unmarked)

    def mark(self, fp="f1", code="c1"):
        return scanmade.mark(fp, words=self.words, unmarked=self.unmarked, code=lambda: code)

    def older(self, sm, code="c1"):
        return scanmade.older(sm, words=self.words, unmarked=self.unmarked, code=lambda: code)

    def map(self):
        return {"fingerprint": "f1", "made_from": self.mark()}

    def _write(self, path, doc):
        with open(path, "w") as f:
            json.dump(doc, f)

    def test_a_map_made_from_what_there_is_is_taken(self):
        self.assertEqual(self.older(self.map()), "")
        self.assertEqual(self.older(json.loads(json.dumps(self.map()))), "")

    def test_a_map_from_before_the_mark_says_nothing_of_itself(self):
        self.assertIn("does not say", self.older({"fingerprint": "f1"}))

    def test_other_code(self):
        self.assertIn("engine", self.older(self.map(), code="c2"))

    def test_another_word_list(self):
        sm = self.map()
        self._write(self.words, {"entries": []})
        self.assertIn("word list", self.older(sm))

    def test_a_word_nobody_marked_that_was_added_since(self):
        """Pulp Fiction, 2026-12-29: the word at 2:18:44 was put in after the scan, and the film was about to
        be made with it in."""
        sm = self.map()
        self._write(os.path.join(self.unmarked, "f2.json"), {"words": []})
        self.assertEqual(self.older(sm), "", "another film's")
        self._write(os.path.join(self.unmarked, "f1.json"), {"words": []})
        self.assertIn("nobody marked", self.older(sm))


class CodeTests(unittest.TestCase):
    def test_the_code_is_all_a_scan_is_made_of(self):
        files = [os.path.relpath(p, os.path.dirname(HERE)) for p in scanmade.files()]
        for name in ("pass1", "slotfit", "vidalign", "lexicon", "seen", "unmarked", "subtitles", "remark", "levels",
                     "plan", "wordplace", "scanmade"):
            self.assertIn(os.path.join("engine", name + ".py"), files)
        for name in ("run_ocr", "run_align"):
            self.assertIn(os.path.join("worker", "lib", name + ".py"), files)
        for name in ("voices", "soundfill", "pass2", "runners", "debugreel"):
            self.assertNotIn(os.path.join("engine", name + ".py"), files, "it makes no map")
        self.assertFalse([f for f in files if os.path.basename(f).startswith("test_")])

    def test_what_the_code_decides_by_beside_itself(self):
        """New weights of the judge are other decisions, and no module changes with them (2026-12-30)."""
        self.assertIn(os.path.join(HERE, "judge.json"), scanmade.files())
        for name in scanmade.BESIDE:
            self.assertTrue(os.path.isfile(os.path.join(HERE, name)), name)

    def test_every_worker_is_known_to_be_the_scans_or_not(self):
        """A new one left out here would change what a scan finds and no waiting film would notice."""
        there = set(n[:-3] for n in os.listdir(WORKERS) if n.startswith("run_") and n.endswith(".py"))
        self.assertEqual(there - set(scanmade.SCANNERS) - set(scanmade.OTHER_WORKERS), set())
        self.assertEqual(set(scanmade.SCANNERS) & set(scanmade.OTHER_WORKERS), set())

    def test_one_letter_in_any_of_them_is_another_mark(self):
        box = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, box)
        paths = [os.path.join(box, n) for n in ("a.py", "b.py")]
        for p in paths:
            with open(p, "w") as f:
                f.write("x = 1\n")
        first = scanmade.code_of(paths)
        self.assertEqual(scanmade.code_of(paths), first)
        with open(paths[1], "w") as f:
            f.write("x = 2\n")
        self.assertNotEqual(scanmade.code_of(paths), first)
        self.assertEqual(scanmade.code_mark(), scanmade.code_mark())


if __name__ == "__main__":
    unittest.main()
