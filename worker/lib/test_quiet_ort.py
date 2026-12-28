"""onnxruntime is loaded one way: with its telemetry off."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class QuietTests(unittest.TestCase):
    def test_the_switch_is_set_before_the_library_is_loaded(self):
        """In a fresh interpreter, so another test's import cannot stand in for it."""
        code = ("import os, sys; os.environ.pop('ORT_DISABLE_TELEMETRY', None); "
                "import quiet_ort; "
                "print(os.environ.get('ORT_DISABLE_TELEMETRY'), 'onnxruntime' in sys.modules, "
                "quiet_ort.onnxruntime.__name__)")
        r = subprocess.run([sys.executable, "-c", code], cwd=HERE, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.stdout.split(), ["1", "True", "onnxruntime"], r.stderr[-300:])

    def test_no_worker_file_loads_it_any_other_way(self):
        """A bare `import onnxruntime` anywhere here brings the telemetry back for that
        process: the switch is read when the library loads, and never again."""
        bare = re.compile(r"^\s*(?:import\s+onnxruntime\b|from\s+onnxruntime\b)", re.M)
        found = []
        for name in sorted(os.listdir(HERE)):
            if name.endswith(".py") and name != "quiet_ort.py":
                with open(os.path.join(HERE, name)) as f:
                    if bare.search(f.read()):
                        found.append(name)
        self.assertEqual(found, [])

    def test_the_order_in_the_module_itself(self):
        with open(os.path.join(HERE, "quiet_ort.py")) as f:
            src = f.read()
        switch = re.search(r'^os\.environ\["ORT_DISABLE_TELEMETRY"\] = "1"$', src, re.M)
        loaded = re.search(r"^import onnxruntime\b", src, re.M)
        self.assertTrue(switch and loaded)
        self.assertLess(switch.start(), loaded.start())


if __name__ == "__main__":
    unittest.main()
