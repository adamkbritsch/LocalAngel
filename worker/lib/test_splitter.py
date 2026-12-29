"""The film-sound splitter: speech, music and everything else, speaker by speaker. The network
is stood in for here; what the real weights do is measured (splitter.py)."""
import contextlib
import io
import os
import shutil
import tempfile
import unittest

import numpy as np

import fetch_describer as fd
import fetch_splitter
import splitter

SR = splitter.RATE


def sixths(batch):
    """A network that calls half of everything speech, a third music and a sixth effects."""
    return {"speech": batch / 2.0, "music": batch / 3.0, "sfx": batch / 6.0}


class BandTests(unittest.TestCase):
    def test_every_frequency_is_in_a_band_and_weighs_one_in_all(self):
        rows = splitter.bands()
        self.assertEqual(len(rows), 64)
        total = np.zeros(splitter.N_FFT // 2 + 1)
        for a, b, w in rows:
            self.assertEqual(len(w), b - a)
            total[a:b] += w
        self.assertTrue(np.allclose(total, 1.0))


class SplitTests(unittest.TestCase):
    def sound(self, seconds, chans=3):
        return np.random.default_rng(1).standard_normal((chans, int(seconds * SR))) * 0.01

    def test_the_parts_line_up_with_the_sound_to_the_sample(self):
        for seconds in (1.0, 9.3):
            x = self.sound(seconds)
            got = splitter.apart(sixths, x, [0, 2])
            self.assertEqual(sorted(got), ["effects", "music", "speech"])
            for part, share in (("speech", 2.0), ("music", 3.0), ("effects", 6.0)):
                self.assertEqual(got[part].shape, x.shape)
                self.assertLess(np.abs(got[part][[0, 2]] - x[[0, 2]] / share).max(), 1e-6)
                self.assertFalse(got[part][1].any())       # a speaker nobody asked about

    def test_a_silent_speaker_is_not_sent(self):
        sent = []

        def net(batch):
            sent.append(len(batch))
            return sixths(batch)
        x = self.sound(5.0)
        x[0] = 0.0
        got = splitter.apart(net, x, [0, 1, 2])
        self.assertFalse(got["speech"][0].any())
        whole = sum(sent)
        del sent[:]
        splitter.apart(net, x, [1, 2])
        self.assertEqual(whole, sum(sent))

    def test_only_at_the_rate_it_was_taught(self):
        with self.assertRaises(ValueError):
            splitter.Splitter.parts(object(), np.zeros((1, 10)), 44100, [0])


class FetchTests(unittest.TestCase):
    def test_the_pin_is_in_git_and_names_its_licence(self):
        doc = fd.load_manifest(fetch_splitter.MODEL_DIR)
        self.assertIsNotNone(doc, "worker/splitter/MODEL.json is the model's pin")
        self.assertIn("CC BY-SA 4.0", doc["license"])
        self.assertEqual([f["name"] for f in doc["files"]], [splitter.WEIGHTS])
        self.assertTrue(doc["files"][0]["url"].startswith("https://zenodo.org/"))

    def test_a_download_that_is_not_the_pinned_file_is_never_kept(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        src = os.path.join(tmp, "from.bin")
        with open(src, "wb") as f:
            f.write(b"good")
        row = {"name": "w.ckpt", "bytes": 4, "sha256": fd.sha256_of(src), "url": "file://" + src}
        doc = dict(fd.build_manifest("who/Model", "1", "mit", []), files=[row])
        fd.write_manifest(doc, tmp)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(fetch_splitter.main(["--dir", tmp, "--check"]), 1)
            self.assertFalse(os.path.exists(os.path.join(tmp, "w.ckpt")))
            self.assertEqual(fetch_splitter.main(["--dir", tmp]), 0)
        self.assertTrue(os.path.exists(os.path.join(tmp, "w.ckpt")))
        os.remove(os.path.join(tmp, "w.ckpt"))
        with open(src, "wb") as f:
            f.write(b"evil")
        with contextlib.redirect_stdout(out):
            self.assertEqual(fetch_splitter.main(["--dir", tmp]), 1)
        self.assertFalse(os.path.exists(os.path.join(tmp, "w.ckpt")))
        self.assertIn("checksum", out.getvalue())


if __name__ == "__main__":
    unittest.main()
