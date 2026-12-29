"""What a stopped fill had finished is taken from where it was kept, and only when nothing that made it changed."""
import os
import shutil
import tempfile
import unittest

import numpy as np

import kept


class KeptTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.x = np.arange(12, dtype="<f4").reshape(6, 2)

    def store(self, by="model/r5"):
        return kept.Kept({"dir": os.path.join(self.d, "kept"), "by": by})

    def test_what_was_put_comes_back_from_another_run(self):
        self.store().put(self.store().name("word", [self.x], [1, 2]), {"why": ["", None]}, [self.x, self.x[:0]])
        doc, arrays = self.store().get(self.store().name("word", [self.x], [1, 2]))
        self.assertEqual(doc, {"why": ["", None]})
        self.assertTrue(np.array_equal(arrays[0], self.x))
        self.assertEqual((arrays[0].dtype, arrays[1].shape), (np.dtype("<f4"), (0, 2)))

    def test_anything_else_that_went_into_it_is_another_name(self):
        name, y = self.store().name("word", [self.x], [1, 2]), self.x.copy()
        y[3, 1] += 1e-6
        others = [self.store().name("scene", [self.x], [1, 2]), self.store().name("word", [y], [1, 2]),
                  self.store().name("word", [self.x.reshape(4, 3)], [1, 2]), self.store().name("word", [self.x], [1, 3]),
                  self.store("model/r6").name("word", [self.x], [1, 2])]
        self.assertEqual(len(set(others + [name])), 6)
        self.assertEqual(self.store().name("word", [self.x], [1, 2]), name)

    def test_another_version_of_the_code_is_another_name(self):
        name = self.store().name("word", [self.x], [])
        real, kept.CODE = kept.CODE, kept.CODE[:-1]
        self.addCleanup(setattr, kept, "CODE", real)
        self.assertNotEqual(self.store().name("word", [self.x], []), name)
        here = os.path.dirname(os.path.abspath(kept.__file__))
        for f in real:
            self.assertTrue(os.path.exists(os.path.join(here, f)), f)

    def test_every_module_that_makes_the_sound_is_in_the_version(self):
        """One left out would hand an edition sound made by code that is no longer there."""
        here, todo, seen = os.path.dirname(os.path.abspath(kept.__file__)), ["run_fill.py"], set()
        while todo:
            f = todo.pop()
            if f in seen:
                continue
            seen.add(f)
            with open(os.path.join(here, f)) as text:
                for line in text:
                    w = line.split()
                    if len(w) > 1 and w[0] in ("import", "from") and os.path.exists(os.path.join(here, w[1] + ".py")):
                        todo.append(w[1] + ".py")
        self.assertEqual(seen - set(kept.CODE), set())

    def test_half_a_file_and_no_file_are_nothing(self):
        s = self.store()
        name = s.name("word", [self.x], [])
        self.assertIsNone(s.get(name))
        s.put(name, {}, [self.x])
        path = os.path.join(self.d, "kept", name + ".npz")
        with open(path, "r+b") as f:
            f.truncate(os.path.getsize(path) // 2)
        self.assertIsNone(self.store().get(name))

    def test_a_full_disk_costs_the_keeping_and_nothing_else(self):
        with open(os.path.join(self.d, "kept"), "w"):
            pass                                          # a file where the folder should be
        s = self.store()
        s.put(s.name("word", [self.x], []), {}, [self.x])
        self.assertIsNone(s.get(s.name("word", [self.x], [])))

    def test_with_nowhere_to_keep_it_nothing_is_kept(self):
        s = kept.Kept(None)
        s.put(s.name("word", [self.x], []), {}, [self.x])
        self.assertIsNone(s.get(s.name("word", [self.x], [])))


if __name__ == "__main__":
    unittest.main()
