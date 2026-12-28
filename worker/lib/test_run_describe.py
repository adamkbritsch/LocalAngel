"""The describing worker: frames and a question in, one sentence a span out.

The model itself is not loaded here (it is gigabytes and a graphics card); what is tested is
everything around it, with the two functions that touch it stood in for."""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout

import run_describe


class PureTests(unittest.TestCase):
    def test_a_graphics_card_first_then_apples_then_the_processor(self):
        self.assertEqual(run_describe.pick_device(True, True), "cuda")
        self.assertEqual(run_describe.pick_device(False, True), "mps")
        self.assertEqual(run_describe.pick_device(False, False), "cpu")

    def test_half_floats_only_where_they_are_fast(self):
        self.assertEqual(run_describe.pick_dtype("cuda"), "bfloat16")
        self.assertEqual(run_describe.pick_dtype("mps"), "float16")
        self.assertEqual(run_describe.pick_dtype("cpu"), "float32")

    def test_only_the_models_own_words_come_back(self):
        self.assertEqual(run_describe.answer_only("User: what?\nAssistant:  Two men   argue. "),
                         "Two men argue.")
        self.assertEqual(run_describe.answer_only("Two men argue."), "Two men argue.")
        self.assertEqual(run_describe.answer_only(None), "")


class MainTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.model = os.path.join(self.d, "model")
        os.makedirs(self.model)
        self.spec, self.out = os.path.join(self.d, "spec.json"), os.path.join(self.d, "out.json")
        self._load, self._describe = run_describe.load, run_describe.describe
        self.addCleanup(setattr, run_describe, "load", self._load)
        self.addCleanup(setattr, run_describe, "describe", self._describe)
        self.loads, self.asked = [], []

        def load(model_dir, device):
            self.loads.append(device)
            return "processor", "model"

        def describe(processor, model, device, images, question, max_new_tokens):
            self.asked.append((len(images), question, max_new_tokens))
            return "Two men argue in a kitchen."

        run_describe.load, run_describe.describe = load, describe

    def picture(self, name):
        from PIL import Image
        p = os.path.join(self.d, name)
        Image.new("RGB", (16, 9), (40, 40, 40)).save(p)
        return p

    def run_main(self, spec, *more):
        with open(self.spec, "w") as f:
            json.dump(spec, f)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = run_describe.main(["--spec", self.spec, "--out", self.out, "--device", "cpu"]
                                     + list(more))
        return code, buf.getvalue().splitlines()

    def test_every_item_is_asked_with_its_pictures_and_written_out(self):
        a, b = self.picture("a.jpg"), self.picture("b.jpg")
        code, lines = self.run_main({"model": self.model, "max_new_tokens": 20, "items": [
            {"id": "d0001", "images": [a, b], "question": "What happens?"},
            {"id": "d0002", "images": [a], "question": "And here?"}]})
        self.assertEqual(code, 0)
        self.assertEqual(self.asked, [(2, "What happens?", 20), (1, "And here?", 20)])
        self.assertEqual(lines[0], "PROGRESS 0/2")
        self.assertEqual(lines[-1], "DESCRIPTIONS %s" % self.out)
        with open(self.out) as f:
            got = json.load(f)
        self.assertEqual(got["results"], [{"id": "d0001", "text": "Two men argue in a kitchen."},
                                          {"id": "d0002", "text": "Two men argue in a kitchen."}])
        self.assertEqual((got["schema"], got["model"], got["device"]), (1, "model", "cpu"))
        self.assertFalse(os.path.exists(self.out + ".part"))

    def test_an_item_whose_picture_cannot_be_opened_is_left_out_not_failed(self):
        a = self.picture("a.jpg")
        code, _lines = self.run_main({"model": self.model, "items": [
            {"id": "d0001", "images": [os.path.join(self.d, "absent.jpg")], "question": "q"},
            {"id": "d0002", "images": [a], "question": "q"}]})
        self.assertEqual(code, 0)
        with open(self.out) as f:
            self.assertEqual([r["id"] for r in json.load(f)["results"]], ["d0002"])

    def test_no_model_folder_is_an_error_line_and_no_file(self):
        code, lines = self.run_main({"model": os.path.join(self.d, "absent"), "items": []})
        self.assertEqual(code, 1)
        self.assertTrue(lines[-1].startswith("ERR no describing model at "))
        self.assertFalse(os.path.exists(self.out))

    def test_a_model_that_will_not_load_is_an_error_line(self):
        def load(model_dir, device):
            raise OSError("no file named model.safetensors")
        run_describe.load = load
        code, lines = self.run_main({"model": self.model, "items": []})
        self.assertEqual(code, 1)
        self.assertIn("ERR could not load the describing model", lines[-1])

    def test_a_full_graphics_card_falls_back_to_the_processor(self):
        def load(model_dir, device):
            self.loads.append(device)
            if device != "cpu":
                raise RuntimeError("CUDA out of memory")
            return "processor", "model"
        run_describe.load = load
        a = self.picture("a.jpg")
        with open(self.spec, "w") as f:
            json.dump({"model": self.model, "items": [{"id": "d1", "images": [a], "question": "q"}]}, f)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = run_describe.main(["--spec", self.spec, "--out", self.out, "--device", "cuda"])
        self.assertEqual(code, 0)
        self.assertEqual(self.loads, ["cuda", "cpu"])
        self.assertTrue(any(l.startswith("NOTE cuda could not take the model") for l in buf.getvalue().splitlines()))
        with open(self.out) as f:
            self.assertEqual(json.load(f)["device"], "cpu")

    def test_what_was_said_is_on_disk_before_the_next_question(self):
        """The engine ends this worker the moment somebody opens a chat with the machine's
        own AI (2026-12-28), and a card can fill up under it: what it has already said is
        read back either way."""
        a, seen = self.picture("a.jpg"), []

        def describe(*_a, **_k):
            if os.path.exists(self.out):
                with open(self.out) as f:
                    seen.append([r["id"] for r in json.load(f)["results"]])
            else:
                seen.append(None)
            if len(seen) == 3:
                raise RuntimeError("CUDA out of memory")
            return "A man walks."
        run_describe.describe = describe
        code, lines = self.run_main({"model": self.model, "items": [
            {"id": "d%d" % n, "images": [a], "question": "q"} for n in (1, 2, 3)]})
        self.assertEqual(code, 1)
        self.assertEqual(seen, [None, ["d1"], ["d1", "d2"]])
        self.assertIn("ERR the describing model failed on d3", lines[-1])
        with open(self.out) as f:
            self.assertEqual(len(json.load(f)["results"]), 2)

    def test_a_machine_without_the_memory_is_not_sent_to_its_processor(self):
        """The Ally: 14 GB of memory, a 9 GB model, and full floats are twice the file. The
        fallback would have had the machine swapping, not describing."""
        gb = 1024 ** 3
        self.assertFalse(run_describe.enough_memory(9 * gb, 11 * gb))
        self.assertTrue(run_describe.enough_memory(9 * gb, 60 * gb))
        self.assertTrue(run_describe.enough_memory(9 * gb, None))     # it cannot say: try
        self.assertEqual(run_describe.parse_meminfo("MemTotal: 15 kB\nMemAvailable:  2048 kB\n"),
                         2048 * 1024)
        self.assertIsNone(run_describe.parse_meminfo("nothing"))

        def load(model_dir, device):
            self.loads.append(device)
            raise RuntimeError("CUDA out of memory")
        run_describe.load = load
        real = run_describe.enough_memory
        self.addCleanup(setattr, run_describe, "enough_memory", real)
        run_describe.enough_memory = lambda *_a: False
        buf = io.StringIO()
        with open(self.spec, "w") as f:
            json.dump({"model": self.model, "items": []}, f)
        with redirect_stdout(buf):
            code = run_describe.main(["--spec", self.spec, "--out", self.out, "--device", "cuda"])
        self.assertEqual((code, self.loads), (1, ["cuda"]))
        self.assertIn("not the memory", buf.getvalue())

    def test_a_model_that_fails_mid_film_fails_the_job(self):
        def describe(*a, **k):
            raise RuntimeError("boom")
        run_describe.describe = describe
        a = self.picture("a.jpg")
        code, lines = self.run_main({"model": self.model, "items": [{"id": "d1", "images": [a], "question": "q"}]})
        self.assertEqual(code, 1)
        self.assertIn("ERR the describing model failed on d1", lines[-1])
        self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
