"""Tests for models.py. The size-mismatch tests encode a live-caught download failure."""
import hashlib
import os
import shutil
import tempfile
import unittest
from unittest import mock

import models


class TestRegistry(unittest.TestCase):
    def test_every_entry_pins_a_size_and_a_hash(self):
        """A size alone catches a truncated file and an error page; a hash catches a wrong-but-
        right-sized one. Both are cheap to store and neither is redundant."""
        for name, (fn, size, sha, sources) in models.REGISTRY.items():
            self.assertTrue(fn, name)
            self.assertGreater(size, 0, name)
            self.assertEqual(len(sha), 64, "%s: sha256 must be 64 hex chars" % name)
            self.assertTrue(sources, "%s: needs at least one source" % name)

    def test_the_first_source_is_anonymously_fetchable(self):
        """live-caught 2026-09-22: GitHub 302s release-asset downloads to a sign-in page for an
        anonymous client, so a `gh` source can never be FIRST — a user is not expected to have it."""
        for name, (_fn, _size, _sha, sources) in models.REGISTRY.items():
            self.assertEqual(sources[0][0], "url", "%s: first source must be a plain URL" % name)

    def test_320n_is_not_in_the_registry(self):
        """It ships inside the nudenet wheel, and Discretion does not use it anyway: at 320x320 a
        letterboxed 2160p frame is a 12x downscale with ~44% black padding."""
        self.assertNotIn("nudenet-320n", models.REGISTRY)


class TestVerify(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.name = "nudenet-640m"
        self.fn, self.size, self.sha, _ = models.REGISTRY[self.name]

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _write(self, data):
        with open(os.path.join(self.d, self.fn), "wb") as f:
            f.write(data)

    def test_missing_file(self):
        ok, why = models.verify(self.name, self.d)
        self.assertFalse(ok)
        self.assertIn("not downloaded", why)

    def test_rejects_the_github_signin_page(self):
        """THE live-caught failure: HTTP 200 with a 47,995-byte HTML sign-in page. Without this
        check that HTML lands on disk as a model and fails much later inside onnxruntime with
        'INVALID_PROTOBUF : Protobuf parsing failed', which points at the wrong problem."""
        self._write(b"<!DOCTYPE html><title>Sign in to GitHub</title>" + b"x" * 47948)
        ok, why = models.verify(self.name, self.d)
        self.assertFalse(ok)
        self.assertIn("size mismatch", why)
        self.assertIn("error page", why)

    def test_rejects_a_truncated_download(self):
        self._write(b"\0" * (self.size - 1))
        self.assertFalse(models.verify(self.name, self.d)[0])

    def test_rejects_right_size_wrong_content(self):
        """A mirror serving a different model of the same length. Only the hash catches this."""
        self._write(b"\0" * self.size)
        ok, why = models.verify(self.name, self.d, deep=True)
        self.assertFalse(ok)
        self.assertIn("sha256 mismatch", why)

    def test_shallow_verify_accepts_right_size_without_hashing(self):
        """The UI polls status() per tick; hashing 1.6 GB on every poll is not acceptable."""
        self._write(b"\0" * self.size)
        self.assertTrue(models.verify(self.name, self.d, deep=False)[0])

    def test_unknown_model(self):
        self.assertFalse(models.verify("nope", self.d)[0])


class TestFetch(unittest.TestCase):
    """curl itself, from a file on this machine."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.data = bytes(range(256)) * 40
        self.models = os.path.join(self.d, "models")
        os.makedirs(self.models)

    def _fetch(self, *served):
        sources = []
        for k, data in enumerate(served):
            path = os.path.join(self.d, "source%d" % k)
            if data is not None:
                with open(path, "wb") as f:
                    f.write(data)
            sources.append(("url", "file://" + path))
        entry = {"m": ("m.bin", len(self.data), hashlib.sha256(self.data).hexdigest(), sources)}
        with mock.patch.object(models, "REGISTRY", entry):
            return models.fetch("m", self.models), models.verify("m", self.models, deep=False)

    def test_the_right_size_and_the_wrong_bytes_are_never_put_in_place(self):
        """The quick look every render takes goes by the size: it took that file for the model
        (bug read 2026-12-29)."""
        (ok, why), quick = self._fetch(b"x" * len(self.data))
        self.assertFalse(ok)
        self.assertIn("sha256", why)
        self.assertEqual(quick, (False, "not downloaded"))
        self.assertEqual(os.listdir(self.models), [])
        self.assertTrue(self._fetch(b"x" * len(self.data), self.data)[0][0], "the next source is asked")

    def test_a_download_that_broke_off_goes_on_from_there(self):
        """It said so, and threw the part away whenever no source got to the end."""
        part = os.path.join(self.models, "m.bin.part")
        with open(part, "wb") as f:
            f.write(self.data[:4000])
        self.assertFalse(self._fetch(None)[0][0])
        self.assertEqual(os.path.getsize(part), 4000)
        self.assertTrue(self._fetch(self.data)[0][0])

    def test_a_part_that_cannot_be_gone_on_from_is_let_go(self):
        with open(os.path.join(self.models, "m.bin.part"), "wb") as f:
            f.write(self.data + b"more")
        self._fetch(None)
        self.assertEqual(os.listdir(self.models), [])


class TestRealModelsOnDisk(unittest.TestCase):
    """These run against the actual downloaded models and are skipped when they are absent."""

    def test_downloaded_models_verify_deeply(self):
        for name in models.REGISTRY:
            path = models.model_path(name)
            if not (path and os.path.exists(path)):
                self.skipTest("%s not downloaded" % name)
            ok, why = models.verify(name, deep=True)
            self.assertTrue(ok, "%s: %s" % (name, why))


class TestCommandBuilders(unittest.TestCase):
    def test_curl_fails_on_http_error_rather_than_saving_the_body(self):
        cmd = models.build_curl_command("https://x/y", "/tmp/y.part")
        self.assertIn("-fsSL", cmd)
        self.assertIn("-C", cmd)          # resume a partial
        self.assertEqual(cmd[-1], "https://x/y")

    def test_curl_writes_to_a_part_file_not_the_destination(self):
        cmd = models.build_curl_command("https://x/y", "/tmp/y.part")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/tmp/y.part")

    def test_gh_builder_shape(self):
        cmd = models.build_gh_command("o/r", "v1", "a.onnx", "/d")
        self.assertEqual(cmd[:3], ["gh", "release", "download"])
        self.assertIn("--clobber", cmd)


class TestProgress(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_counts_a_partial_download(self):
        """The UI polls on-disk size rather than parsing curl's output, because curl's \\r meter
        never reaches a line-buffered reader."""
        fn = models.REGISTRY["nudenet-640m"][0]
        with open(os.path.join(self.d, fn + ".part"), "wb") as f:
            f.write(b"x" * 1234)
        self.assertEqual(models.downloaded_bytes("nudenet-640m", self.d), 1234)

    def test_zero_when_absent(self):
        self.assertEqual(models.downloaded_bytes("nudenet-640m", self.d), 0)
        self.assertEqual(models.downloaded_bytes("nope", self.d), 0)


if __name__ == "__main__":
    unittest.main()
