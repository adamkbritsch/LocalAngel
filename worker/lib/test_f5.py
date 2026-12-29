"""The speaking model (f5.py): the parts a mistake in would make it say something else."""
import os
import unittest

import numpy as np
import torch

import f5

MODEL_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "voice"))


class CharacterTests(unittest.TestCase):
    # CHECKED against the package's own segmenter on all 2,560 lines of Pulp Fiction.
    CASES = (("I would.", "I would."),
             ("It is very...", "It is very ..."),                  # a run of marks is one piece
             ("What? I... no.", "What? I ... no."),
             ("a five-dollar shake", "a five-dollar shake"),       # and so is a hyphenated word
             ("Wait--what?", "Wait -- what?"),
             ("(yes)", "( yes)"),
             ("I paid $1.50 for it, 50% off", "I paid $ 1.50 for it, 50% off"),
             ('He said "no."', 'He said "no."'))

    def test_a_line_is_spelled_as_the_model_was_taught(self):
        for text, want in self.CASES:
            self.assertEqual("".join(f5.characters(text)), want, text)

    def test_the_printers_marks_are_the_typewriters(self):
        self.assertEqual("".join(f5.characters("I\u2019d wear \u201cit\u201d; so")), "I'd wear \"it\", so")


class SoundTests(unittest.TestCase):
    def test_the_picture_is_the_vocoders_own(self):
        # Reference: torchaudio's MelSpectrogram as vocos 0.1.0 sets it up, on the same samples.
        r, n = np.random.RandomState(6), 12000
        x = (.2 * np.sin(2 * np.pi * 330 * np.arange(n) / 24000) + .02 * r.randn(n)).astype(np.float32)
        got = f5.mel(torch.tensor(x)[None])[0].numpy()
        self.assertEqual(got.shape, (47, 100))
        want = [[1.41, 3.1487, .054, 1.1641], [-2.227, 3.7949, -.0006, 1.6709], [1.0076, 3.7283, -.4937, 1.9029]]
        np.testing.assert_allclose(got[[0, 20, 46]][:, [0, 12, 40, 99]], want, atol=2e-3)

    def test_it_looks_from_noise_to_sound_and_most_closely_at_first(self):
        t = f5.times(16)
        self.assertEqual((len(t), float(t[0])), (17, 0.0))
        self.assertAlmostEqual(float(t[-1]), 1.0, places=6)
        step = t[1:] - t[:-1]
        self.assertTrue(bool((step > 0).all()))
        self.assertLess(float(step[0]), float(step[-1]))
        self.assertEqual(len(f5.times(8)), 9)


class NetworkTests(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(0)
        self.net = f5.Network(30, dim=64, depth=2, heads=4, head=16, text_dim=32, text_layers=2).eval()

    def run_net(self, text, n=40, k=1):
        x = torch.randn(1, n, f5.MELS, generator=torch.Generator().manual_seed(1)).expand(k, -1, -1)
        with torch.inference_mode():
            texts = tuple(v.expand(k, -1, -1) for v in self.net.texts(text, n))
            return self.net(x, x * 0, texts, torch.tensor([.3]), self.net.rope(n, torch.float32))

    def test_a_length_in_is_that_length_out_with_and_without_the_text(self):
        yes, no = self.run_net(torch.tensor([[1, 2, 3]]), k=2)
        self.assertEqual((tuple(yes.shape), tuple(no.shape)), ((2, 40, 100), (2, 40, 100)))
        self.assertGreater(float((yes - no).abs().max()), 0.0)

    def test_the_words_matter_and_only_where_they_are_wanted(self):
        a, b = self.run_net(torch.tensor([[1, 2, 3]])), self.run_net(torch.tensor([[1, 2, 4]]))
        self.assertGreater(float((a[0] - b[0]).abs().max()), 0.0)
        self.assertEqual(float((a[1] - b[1]).abs().max()), 0.0)

    def test_takes_made_together_are_the_takes_made_apart(self):
        one, _ = self.run_net(torch.tensor([[1, 2, 3]]), k=1)
        two, _ = self.run_net(torch.tensor([[1, 2, 3]]), k=2)
        self.assertLess(float((one[0] - two[1]).abs().max()), 1e-5)

    def test_the_vocoder_gives_a_frame_of_sound_for_a_frame_of_picture(self):
        voc = f5.Vocoder(dim=16, inner=32, layers=1).eval()
        with torch.inference_mode():
            self.assertEqual(tuple(voc(torch.zeros(2, 21, 100)).shape), (2, 20 * f5.HOP))


@unittest.skipUnless(os.path.exists(os.path.join(MODEL_DIR, f5.WEIGHTS)), "the voice model is not on this machine")
class WeightTests(unittest.TestCase):
    def test_the_pinned_weights_are_this_network(self):
        # Names and shapes only: reading 1.3 GB is the worker's job, not a test's.
        from safetensors import safe_open
        prefix = "ema_model.transformer."
        with safe_open(os.path.join(MODEL_DIR, f5.WEIGHTS), "pt") as f:
            have = dict((k[len(prefix):], tuple(f.get_slice(k).get_shape())) for k in f.keys()
                        if k.startswith(prefix) and "rotary_embed" not in k)
        with torch.device("meta"):
            net = f5.Network(len(f5.read_vocab(os.path.join(MODEL_DIR, f5.VOCAB))))
        self.assertEqual(have, dict((k, tuple(v.shape)) for k, v in net.state_dict().items()))


if __name__ == "__main__":
    unittest.main()
