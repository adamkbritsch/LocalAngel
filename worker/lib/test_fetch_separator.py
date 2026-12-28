"""The separation model's folder is fetched and proven by the describing model's own code
(fetch_describer.py); what is its own is the folder and the bag file."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

import fetch_describer as fd
import fetch_separator as fs


class Tests(unittest.TestCase):
    def test_the_bag_file_is_part_of_this_model_and_not_of_the_other(self):
        self.assertTrue(fd.wanted("htdemucs.yaml", fs.WANTED_SUFFIXES))
        self.assertTrue(fd.wanted("955717e8.safetensors", fs.WANTED_SUFFIXES))
        self.assertFalse(fd.wanted("htdemucs.yaml"))
        self.assertFalse(fd.wanted("README.md", fs.WANTED_SUFFIXES))

    def test_its_folder_is_its_own(self):
        self.assertEqual(os.path.basename(fs.MODEL_DIR), "separator")
        self.assertNotEqual(fs.MODEL_DIR, fd.MODEL_DIR)
        self.assertEqual(os.path.dirname(fs.MODEL_DIR), os.path.dirname(fd.MODEL_DIR))

    def test_the_pinned_manifest_names_the_weights_and_the_bag(self):
        doc = fd.load_manifest(fs.MODEL_DIR)
        self.assertIsNotNone(doc, "worker/separator/MODEL.json is the model's pin and is in git")
        names = [f["name"] for f in doc["files"]]
        self.assertEqual(len([n for n in names if n.endswith(".yaml")]), 1)
        self.assertTrue(any(n.endswith(".safetensors") for n in names))
        self.assertEqual(len(doc["revision"]), 40)

    def test_check_proves_a_folder_and_names_what_is_wrong_with_it(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "a.yaml"), "w") as f:
            f.write("models: ['x']\n")
        rows = [("a.yaml", os.path.getsize(os.path.join(tmp, "a.yaml")),
                 fd.sha256_of(os.path.join(tmp, "a.yaml"))), ("x.safetensors", 4, "0" * 64)]
        fd.write_manifest(fd.build_manifest("who/Model", "c" * 40, "mit", rows), tmp)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fd.main(["--dir", tmp, "--check"], model_dir=fs.MODEL_DIR,
                           suffixes=fs.WANTED_SUFFIXES, what="separation")
        self.assertEqual(code, 1)
        self.assertIn("x.safetensors missing", out.getvalue())
        with open(os.path.join(tmp, "MODEL.json")) as f:
            self.assertEqual(json.load(f)["source"], "who/Model")


if __name__ == "__main__":
    unittest.main()
