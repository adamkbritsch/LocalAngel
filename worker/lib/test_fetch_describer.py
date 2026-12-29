"""The describing model's fetch-and-verify script, with the network stood in for."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest

import fetch_describer as fd


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Harness(unittest.TestCase):
    FILES = {"config.json": b"{}", "model-00001-of-00002.safetensors": b"weights-one",
             "model-00002-of-00002.safetensors": b"weights-two", "tokenizer.json": b"[]"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir = os.path.join(self.tmp, "describer")
        os.makedirs(self.dir)
        self.fetched = []
        self._download = fd._download
        self.addCleanup(setattr, fd, "_download", self._download)

        def fake_download(source, revision, name, model_dir):
            self.fetched.append((source, revision, name))
            with open(os.path.join(model_dir, name), "wb") as f:
                f.write(self.FILES[name])
        fd._download = fake_download

    def pin(self, present=None):
        """A manifest for FILES, with `present` (default: all) of them on disk."""
        rows = [(n, len(d), sha(d)) for n, d in self.FILES.items()]
        fd.write_manifest(fd.build_manifest("org/Test-VL-1B", "abcdef0123456789", "apache-2.0", rows),
                          self.dir)
        for n in (self.FILES if present is None else present):
            with open(os.path.join(self.dir, n), "wb") as f:
                f.write(self.FILES[n])

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fd.main(["--dir", self.dir] + list(argv))
        return code, out.getvalue()


class WantedTests(unittest.TestCase):
    def test_the_model_is_its_configuration_tokenizer_and_weights(self):
        for n in ("config.json", "model-00001-of-00002.safetensors", "tokenizer.json",
                  "merges.txt", "chat_template.jinja", "LICENSE"):
            self.assertTrue(fd.wanted(n), n)

    def test_the_card_pictures_and_sub_folders_are_not_the_model(self):
        for n in ("README.md", ".gitattributes", "demo.png", "onnx/model.onnx",
                  "gguf/model.safetensors", "", None, fd.MANIFEST):
            self.assertFalse(fd.wanted(n), n)


class ManifestTests(Harness):
    def test_the_manifest_pins_the_revision_and_every_files_size_and_checksum(self):
        self.pin()
        doc = fd.load_manifest(self.dir)
        self.assertEqual((doc["name"], doc["source"], doc["revision"], doc["license"]),
                         ("Test-VL-1B", "org/Test-VL-1B", "abcdef0123456789", "apache-2.0"))
        self.assertEqual([f["name"] for f in doc["files"]], sorted(self.FILES))
        one = [f for f in doc["files"] if f["name"] == "config.json"][0]
        self.assertEqual((one["bytes"], one["sha256"]), (2, sha(b"{}")))

    def test_the_engine_reads_the_same_manifest(self):
        """engine/describe.py decides "is the model here" from this file: same name, same
        schema, the fields it reads."""
        self.pin()
        with open(os.path.join(self.dir, "MODEL.json")) as f:
            doc = json.load(f)
        self.assertEqual(doc["schema"], 1)
        self.assertTrue(all(set(("name", "bytes", "sha256")) <= set(f) for f in doc["files"]))

    def test_no_manifest_or_an_unreadable_one_is_none(self):
        self.assertIsNone(fd.load_manifest(self.dir))
        with open(os.path.join(self.dir, fd.MANIFEST), "w") as f:
            f.write("{not json")
        self.assertIsNone(fd.load_manifest(self.dir))


class VerifyTests(Harness):
    def test_a_whole_model_verifies(self):
        self.pin()
        self.assertEqual(fd.verify(fd.load_manifest(self.dir), self.dir), [])

    def test_a_missing_a_short_and_a_changed_file_are_each_named(self):
        self.pin()
        os.remove(os.path.join(self.dir, "tokenizer.json"))
        with open(os.path.join(self.dir, "config.json"), "wb") as f:
            f.write(b"{")
        with open(os.path.join(self.dir, "model-00001-of-00002.safetensors"), "wb") as f:
            f.write(b"WEIGHTS-ONE")                       # the right size, the wrong bytes
        bad = dict(fd.verify(fd.load_manifest(self.dir), self.dir))
        self.assertEqual(bad["tokenizer.json"], "missing")
        self.assertIn("is 1 bytes, not 2", bad["config.json"])
        self.assertIn("checksum", bad["model-00001-of-00002.safetensors"])
        self.assertNotIn("model-00002-of-00002.safetensors", bad)


class FetchTests(Harness):
    def test_only_what_is_missing_is_fetched_from_the_pinned_revision(self):
        self.pin(present=["config.json", "tokenizer.json"])
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.fetched), [
            ("org/Test-VL-1B", "abcdef0123456789", "model-00001-of-00002.safetensors"),
            ("org/Test-VL-1B", "abcdef0123456789", "model-00002-of-00002.safetensors")])
        self.assertIn("OK Test-VL-1B at abcdef012345: 4 files", out)

    def test_a_file_of_the_right_size_with_the_wrong_bytes_is_fetched_again(self):
        """It was named at every run and never mended: what was missing went by the size alone."""
        self.pin()
        with open(os.path.join(self.dir, "model-00001-of-00002.safetensors"), "wb") as f:
            f.write(b"weights-ONE")
        code, out = self.run_main()
        self.assertEqual((code, [f[2] for f in self.fetched]), (0, ["model-00001-of-00002.safetensors"]), out)

    def test_a_whole_model_fetches_nothing(self):
        self.pin()
        code, _out = self.run_main()
        self.assertEqual((code, self.fetched), (0, []))

    def test_check_touches_nothing_and_says_what_is_wrong(self):
        self.pin(present=["config.json"])
        code, out = self.run_main("--check")
        self.assertEqual(code, 1)
        self.assertEqual(self.fetched, [])
        self.assertIn("ERR", out)
        self.assertIn("tokenizer.json missing", out)

    def test_a_download_that_arrives_wrong_is_an_error_not_a_model(self):
        self.pin(present=["config.json", "tokenizer.json", "model-00002-of-00002.safetensors"])
        self.FILES = dict(self.FILES, **{"model-00001-of-00002.safetensors": b"weights-ONE"})
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("does not match its checksum", out)

    def test_a_failed_download_is_reported(self):
        self.pin(present=["config.json"])

        def boom(*_a):
            raise OSError("no route to host")
        fd._download = boom
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("ERR could not fetch", out)
        self.assertIn("no route to host", out)

    def test_a_folder_with_no_manifest_says_so(self):
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("ERR no MODEL.json", out)


if __name__ == "__main__":
    unittest.main()
