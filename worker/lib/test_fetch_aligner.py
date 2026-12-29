"""The aligner's folder is fetched and proven by the describing model's own code
(fetch_describer.py); what is its own is the folder."""
import json
import os
import unittest

import fetch_aligner as fa
import fetch_describer as fd


class Tests(unittest.TestCase):
    def test_its_folder_is_its_own(self):
        self.assertEqual(os.path.basename(fa.MODEL_DIR), "aligner")
        self.assertEqual(os.path.dirname(fa.MODEL_DIR), os.path.dirname(fd.MODEL_DIR))

    def test_the_pinned_manifest_is_whole(self):
        doc = fd.load_manifest(fa.MODEL_DIR)
        self.assertIsNotNone(doc, "worker/aligner/MODEL.json is the model's pin and is in git")
        names = [f["name"] for f in doc["files"]]
        self.assertIn("model.safetensors", names)
        self.assertEqual(len(doc["revision"]), 40)
        for name in names:
            if not name.endswith(fd.WEIGHT_SUFFIXES):
                self.assertTrue(os.path.isfile(os.path.join(fa.MODEL_DIR, name)), name)

    def test_the_letters_it_reads_are_in_git(self):
        with open(os.path.join(fa.MODEL_DIR, "vocab.json")) as f:
            vocab = json.load(f)
        self.assertTrue(set("ABCDEFGHIJKLMNOPQRSTUVWXYZ'|") <= set(vocab))
        self.assertIn("<pad>", vocab)


if __name__ == "__main__":
    unittest.main()
