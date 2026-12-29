"""Tests for worker.py — the engine side of the process boundary."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import cancel
import procs
import worker


class TestCommand(unittest.TestCase):
    def test_invokes_the_worker_venv_not_the_engine_python(self):
        """The quarantine is the point: the engine stays 3.9-compatible and free of the ML tree."""
        cmd = worker.build_detect_command("/f", "/o.json", 12)
        self.assertIn("worker/.venv/bin/python", cmd[0])
        self.assertIn("run_detect.py", cmd[1])

    def test_passes_the_stride_because_the_ordinal_is_authoritative(self):
        """The worker derives the source frame as k*stride; the filename cannot be trusted, since
        -frame_pts is written in the filter graph's timebase."""
        cmd = worker.build_detect_command("/f", "/o.json", 12)
        self.assertEqual(cmd[cmd.index("--stride") + 1], "12")

    def test_size_and_cpu_are_optional(self):
        self.assertNotIn("--size", worker.build_detect_command("/f", "/o", 12))
        self.assertIn("--size", worker.build_detect_command("/f", "/o", 12, size=960))
        self.assertIn("--cpu", worker.build_detect_command("/f", "/o", 12, cpu=True))


class TestMarkers(unittest.TestCase):
    def test_progress(self):
        self.assertEqual(worker.parse_marker("PROGRESS 50/122"), ("progress", (50, 122)))

    def test_detections_path_may_contain_spaces(self):
        kind, val = worker.parse_marker("DETECTIONS /a b/c.json")
        self.assertEqual((kind, val), ("detections", "/a b/c.json"))

    def test_error(self):
        self.assertEqual(worker.parse_marker("ERR session: boom"), ("error", "session: boom"))

    def test_unrecognised_lines_are_ignored_not_misread(self):
        """The worker's stdout also carries library chatter; a loose parser would turn a CoreML
        warning into a fake progress event."""
        for line in ("", "   ", "E5RT encountered an STL exception", "PROGRESS", "random"):
            self.assertEqual(worker.parse_marker(line), (None, None))


class HungWorkerTests(unittest.TestCase):
    """The engine reads a worker line by line, so its time limits were only looked at once the worker had
    closed its output: one that hung held the film for good (bug read 2026-12-29)."""

    RUNS = {"detect": lambda o, on: worker.run_detect("f", o, 12, on_progress=on),
            "embed": lambda o, on: worker.run_embed("f", o, on_progress=on),
            "audio": lambda o, on: worker.run_audio("w", "m", o, on_progress=on),
            "faces": lambda o, on: worker.run_faces("f", "c", "m", o, on_progress=on),
            "ocr": lambda o, on: worker.run_ocr(["m"], o, on_progress=on),
            "caption": lambda o, on: worker.run_caption("s", o),
            "describe": lambda o, on: worker.run_describe("s", o, on_progress=on),
            "fill": lambda o, on: worker.run_fill("s", o, on_progress=on),
            "voice": lambda o, on: worker.run_voice("s", o, on_progress=on),
            "follow": lambda o, on: worker.run_follow("s", o, on_progress=on)}
    MARKS = {"detect": "DETECTIONS", "embed": "EMBEDDINGS", "audio": "AUDIO_EVENTS", "faces": "FACES",
             "ocr": "OCR", "caption": "CAPTIONS", "describe": "DESCRIPTIONS", "fill": "FILLS", "voice": "VOICES",
             "follow": "FOLLOWED"}

    def _run(self, kind, code, seconds):
        """What run_<kind> answers of a worker that is this code."""
        got, kids, popen = [], [], worker.subprocess.Popen

        def start(*a, **k):
            kids.append(popen(*a, **k))
            return kids[-1]
        with mock.patch.object(worker, "build_%s_command" % kind,
                               lambda *a, **k: [sys.executable, "-c", code]), \
                mock.patch.object(worker.subprocess, "Popen", start):
            t = threading.Thread(target=lambda: got.append(self.RUNS[kind]("/o", None)), daemon=True)
            t.start()
            t.join(seconds)
            for p in kids:
                if p.poll() is None:
                    p.kill()
            t.join(5)
            for p in kids:
                p.stdout.close()
        return got[0] if got else (None, "still waiting")

    def test_a_worker_that_stands_still_is_ended(self):
        with mock.patch.object(worker, "STILL_SECONDS", 1.0, create=True):
            for kind in sorted(self.RUNS):
                t0 = time.time()
                ok, why = self._run(kind, "import time; time.sleep(60)", 15)
                self.assertLess(time.time() - t0, 12, kind)
                self.assertFalse(ok)
                self.assertIn("stopped working", why, kind)

    def test_what_a_worker_says_to_nobody_does_not_stop_it(self):
        """run_detect read one of its two outputs: a full pipe on the other and both wait for ever."""
        for kind in sorted(self.RUNS):
            ok, why = self._run(kind, "import sys; sys.stderr.write('chatter\\n' * 40000); "
                                      "print('%s /o', flush=True)" % self.MARKS[kind], 15)
            self.assertTrue(ok, (kind, why))

    def test_a_line_that_is_no_text_is_chatter_too(self):
        for kind in sorted(self.RUNS):
            ok, why = self._run(kind, "import sys; sys.stdout.buffer.write(b'caf\\xe9\\n'); "
                                      "print('%s /o', flush=True)" % self.MARKS[kind], 15)
            self.assertTrue(ok, (kind, why))


class OcrSeamTests(unittest.TestCase):
    def test_the_ocr_command_carries_every_manifest_and_the_custom_words(self):
        argv = worker.build_ocr_command(["/a.json", "/b.json"], "/o.json", "/w.json", python="py", script="s")
        self.assertEqual(argv[:2], ["py", "s"])
        self.assertEqual([argv[i + 1] for i, x in enumerate(argv) if x == "--manifest"], ["/a.json", "/b.json"])
        self.assertEqual(argv[argv.index("--custom-words") + 1], "/w.json")

    def test_the_ocr_marker_is_recognised(self):
        self.assertEqual(worker.parse_marker("OCR /x/ocr.json"), ("ocr", "/x/ocr.json"))

    def test_the_readers_own_line_is_not_a_marker_the_reading_loop_acts_on(self):
        self.assertEqual(worker.parse_marker("READER Tesseract 5.5.4"), (None, None))

    def test_the_probe_starts_the_reader_and_reads_nothing(self):
        self.assertEqual(worker.build_ocr_probe_command(python="py", script="s"), ["py", "s", "--probe"])

    def test_the_probes_answer_is_the_readers_name_or_why_there_is_none(self):
        self.assertEqual(worker.parse_reader("READER Tesseract 5.5.4\n"), ("Tesseract 5.5.4", None))
        self.assertEqual(worker.parse_reader("some library chatter\nREADER Vision text recognition, revision 3\n"),
                         ("Vision text recognition, revision 3", None))
        self.assertEqual(worker.parse_reader("ERR no subtitle reader (tesseract): not on this machine\n"),
                         (None, "no subtitle reader (tesseract): not on this machine"))
        self.assertEqual(worker.parse_reader("Traceback (most recent call last):\n  boom\n"), (None, None))
        self.assertEqual(worker.parse_reader(""), (None, None))
        self.assertEqual(worker.parse_reader(None), (None, None))

    def test_the_caption_marker_and_command(self):
        self.assertEqual(worker.parse_marker("CAPTIONS /x/drawn.json"),
                         ("captions", "/x/drawn.json"))
        cmd = worker.build_caption_command("/s.json", "/o.json", python="py", script="run.py")
        self.assertEqual(cmd, ["py", "run.py", "--spec", "/s.json", "--out", "/o.json"])
        self.assertTrue(worker.RUN_CAPTION.endswith("worker/lib/run_caption.py"))

    def test_the_describing_marker_and_command(self):
        self.assertEqual(worker.parse_marker("DESCRIPTIONS /x/said.json"),
                         ("descriptions", "/x/said.json"))
        cmd = worker.build_describe_command("/s.json", "/o.json", python="py", script="run.py")
        self.assertEqual(cmd, ["py", "run.py", "--spec", "/s.json", "--out", "/o.json"])
        self.assertTrue(worker.RUN_DESCRIBE.endswith("worker/lib/run_describe.py"))

    def test_the_following_marker_and_command(self):
        self.assertEqual(worker.parse_marker("FOLLOWED /x/places.json"), ("followed", "/x/places.json"))
        cmd = worker.build_follow_command("/s.json", "/o.json", python="py", script="run.py")
        self.assertEqual(cmd, ["py", "run.py", "--spec", "/s.json", "--out", "/o.json"])
        self.assertTrue(worker.RUN_FOLLOW.endswith("worker/lib/run_follow.py"))


class FollowSeamTests(unittest.TestCase):
    def run_it(self, program, **kw):
        with mock.patch.object(worker, "build_follow_command", lambda spec, out: [sys.executable, "-c", program]):
            return worker.run_follow("/s.json", "/o.json", **kw)

    def test_it_says_where_the_answer_is_and_how_far_it_is(self):
        far = []
        got = self.run_it("print('PROGRESS 1/2'); print('PROGRESS 2/2'); print('FOLLOWED /o.json')",
                          on_progress=lambda n, t: far.append((n, t)))
        self.assertEqual((got, far), ((True, "/o.json"), [(1, 2), (2, 2)]))

    def test_one_that_fails_says_why(self):
        self.assertEqual(self.run_it("print('ERR following spec unreadable: x'); raise SystemExit(1)"),
                         (False, "following spec unreadable: x"))
        self.assertEqual(self.run_it("raise SystemExit(3)"), (False, "following worker exited 3"))
        self.assertEqual(self.run_it("raise ValueError('no such codec')"), (False, "ValueError: no such codec"))
        self.assertFalse(self.run_it("print('FOLLOWED /o.json'); raise SystemExit(1)")[0])

    def test_one_that_was_ended_for_a_session_is_asked_again(self):
        ended = [True, False]
        with mock.patch.object(procs, "gave_way", lambda p: ended.pop(0)):
            got = self.run_it("import os, sys\np = '%s'\nonce = os.path.exists(p)\nopen(p, 'w').close()\n"
                              "print('FOLLOWED /o.json')\nsys.exit(0 if once else 1)" % self.mark)
        self.assertEqual((got, ended), ((True, "/o.json"), [False]))

    def test_a_stop_is_a_stop(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.run_it("import time; time.sleep(60)", abort=stop), (False, cancel.REASON))

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.mark = os.path.join(d, "ran")


if __name__ == "__main__":
    unittest.main()
