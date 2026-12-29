"""The voice folder (fetch_voice.py): three models' files, each from its own pinned place."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import fetch_voice


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.files = {("a/speaks", "r1", "deep/one.bin"): b"one", ("b/hears", "r2", "two.onnx"): b"two!"}
        doc = {"schema": 1, "name": "v", "revision": "r1", "files": [
            {"name": n, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest(),
             "source": s, "revision": r, "path": p, "license": "x"}
            for n, ((s, r, p), b) in zip(("speaks.bin", "hears.onnx"), self.files.items())]}
        with open(os.path.join(self.d, "MODEL.json"), "w") as f:
            json.dump(doc, f)
        self.asked = []

        def download(source, name, revision=None):
            self.asked.append((source, revision, name))
            path = os.path.join(self.d, "cache")
            with open(path, "wb") as f:
                f.write(self.files[(source, revision, name)])
            return path
        p = mock.patch.object(fetch_voice, "_hub", side_effect=download)
        p.start()
        self.addCleanup(p.stop)

    def test_each_file_comes_from_its_own_model_at_its_own_revision(self):
        self.assertEqual(fetch_voice.main(["--dir", self.d]), 0)
        self.assertEqual(self.asked, list(self.files))
        with open(os.path.join(self.d, "hears.onnx"), "rb") as f:
            self.assertEqual(f.read(), b"two!")

    def test_what_is_there_is_not_fetched_again(self):
        fetch_voice.main(["--dir", self.d])
        fetch_voice.main(["--dir", self.d])
        self.assertEqual(len(self.asked), 2)

    def test_the_wrong_bytes_are_refused(self):
        self.files[("b/hears", "r2", "two.onnx")] = b"bad!"
        self.assertEqual(fetch_voice.main(["--dir", self.d]), 1)

    def test_a_check_touches_nothing(self):
        self.assertEqual(fetch_voice.main(["--dir", self.d, "--check"]), 1)
        self.assertEqual(self.asked, [])


class PinTests(unittest.TestCase):
    def test_the_repos_own_pin_names_every_file_the_worker_opens(self):
        import f5
        doc = fetch_voice.fetch_describer.load_manifest(fetch_voice.MODEL_DIR)
        rows = dict((f["name"], f) for f in doc["files"])
        self.assertEqual(set(rows), {f5.WEIGHTS, f5.VOCAB, f5.VOCODER, "speaker.onnx"})
        for f in doc["files"]:
            self.assertEqual((len(f["revision"]), len(f["sha256"]), bool(f["license"])), (40, 64, True))


if __name__ == "__main__":
    unittest.main()
