#!/usr/bin/python3
"""Tests for engine/whispercard.py: whisper on the NVIDIA card, and never at the cost of a listen."""
import os
import shutil
import tempfile
import unittest

import asr
import cancel
import card
import procs
import whispercard


class Ran(object):
    def __init__(self, stderr="", returncode=0):
        self.stderr, self.returncode = stderr, returncode


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        for d in ("bin", "opt/whisper.cpp/lib", "opt/ggml/lib"):
            os.makedirs(os.path.join(self.home, d))
        self.whisper, self.icd, self.loader = (os.path.join(self.home, n) for n in
                                               ("bin/whisper-cli", "nvidia.json", "ld.so"))
        for p in (self.whisper, self.icd, self.loader):
            open(p, "w").close()

    def _command(self, cmd=None):
        cmd = [self.whisper, "-m", "x"] if cmd is None else cmd
        return whispercard.command(cmd, icd=self.icd, loader=self.loader)

    def test_the_systems_own_libraries_are_used_and_only_the_nvidia_driver(self):
        self.assertEqual(self._command(), [
            "/usr/bin/env", "VK_DRIVER_FILES=" + self.icd, self.loader, "--inhibit-rpath", "", "--library-path",
            "%s:%s" % (os.path.join(self.home, "opt/whisper.cpp/lib"), os.path.join(self.home, "opt/ggml/lib")),
            self.whisper, "-m", "x"])

    def test_no_driver_no_loader_or_another_whisper_is_no_command(self):
        for gone in (self.icd, self.loader, os.path.join(self.home, "opt/ggml/lib")):
            os.rename(gone, gone + ".away")
            self.assertIsNone(self._command(), gone)
            os.rename(gone + ".away", gone)
        self.assertIsNone(self._command(["whisper-cli", "-m", "x"]))
        self.assertIsNone(self._command([]))

    def test_the_card_is_ready_only_when_whisper_itself_finds_it(self):
        found = "ggml_vulkan: 0 = NVIDIA GeForce RTX 3080 Laptop GPU (NVIDIA) | uma: 0\n"
        for says, there, hidden, want in (
                (found, 9000, None, True), ("load_backend: loaded CPU backend", 9000, None, False),
                ("ggml_vulkan: 0 = AMD Ryzen Z1 Extreme (RADV PHOENIX) (radv)", 9000, None, False),
                (found, None, None, False), (found, 9000, "", False), (found, 9000, "0", True)):
            ran = []
            self.assertEqual(whispercard.ready(
                [self.whisper], run=lambda *a, **k: ran.append(a) or Ran(says), free=lambda: there,
                env={} if hidden is None else {"CUDA_VISIBLE_DEVICES": hidden}, asked={},
                command=lambda c: self._command(c)), want, (says, there, hidden))

    def test_whisper_is_asked_once_and_the_card_every_time(self):
        """It is plugged in by a cable."""
        ran, there, asked = [], [9000], {}
        ask = lambda: whispercard.ready(
            [self.whisper], run=lambda *a, **k: ran.append(a) or Ran("ggml_vulkan: 0 = NVIDIA X"),
            free=lambda: there[0], env={}, asked=asked, command=lambda c: self._command(c))
        self.assertTrue(ask() and ask())
        there[0] = None
        self.assertFalse(ask())
        self.assertEqual(len(ran), 1)

    def test_a_whisper_that_cannot_be_asked_is_not_ready(self):
        def broken(*_a, **_k):
            raise OSError("no")
        self.assertFalse(whispercard.ready([self.whisper], run=broken, free=lambda: 9000, env={}, asked={},
                                           command=lambda c: self._command(c)))


class ListenTests(unittest.TestCase):
    """asr._listen: the card where it can be had, the machine's own chip in every other case."""

    def setUp(self):
        self.ran, self.takes, self.let_go, self.answers = [], [], [], []
        self.busy, self.there = False, True
        for mod, name in ((card, "take"), (procs, "run_capture"),
                          (whispercard, "ready"), (whispercard, "command")):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
        test = self

        class Hold(card.Hold):
            def release(self):
                test.let_go.append(len(test.ran))

        def take(need, abort=None, patience=None, **_k):
            test.takes.append((need, patience))
            if need and test.busy:
                return None, card.BUSY
            return Hold(), ""

        def run_capture(cmd, **k):
            test.assertTrue(k.get("card"))
            test.ran.append(cmd)
            return test.answers.pop(0) if test.answers else procs.Result(0, "", "")
        card.take, procs.run_capture = take, run_capture
        whispercard.ready = lambda _cmd: test.there
        whispercard.command = lambda cmd: ["CARD"] + list(cmd)

    def test_the_card_is_held_while_it_listens(self):
        self.assertEqual(asr._listen(["w"]).returncode, 0)
        self.assertEqual(self.ran, [["CARD", "w"]])
        self.assertEqual(self.takes, [(whispercard.CARD_MIB, 0)])
        self.assertEqual(self.let_go, [1])                      # after the run, not before it

    def test_a_card_somebody_else_has_is_not_waited_for(self):
        self.busy = True
        asr._listen(["w"])
        self.assertEqual((self.ran, self.takes), ([["w"]], [(whispercard.CARD_MIB, 0), (0, 0)]))

    def test_without_a_card_it_is_as_it_was(self):
        self.there = False
        asr._listen(["w"])
        self.assertEqual((self.ran, self.takes, self.let_go), ([["w"]], [(0, 0)], [0]))

    def test_what_the_card_could_not_do_is_done_without_it(self):
        self.answers = [procs.Result(134, "", "aborted")]
        left = [["w", "a", "b"], ["w", "b"]]
        self.assertEqual(asr._listen(lambda: left.pop(0)).returncode, 0)
        self.assertEqual(self.ran, [["CARD", "w", "a", "b"], ["w", "b"]])      # only what is left

    def test_a_listen_ended_for_a_session_starts_over_on_the_card(self):
        self.answers = [procs.Result(-9, "", "", gave_way=True)]
        asr._listen(["w"])
        self.assertEqual(self.ran, [["CARD", "w"]] * 2)

    def test_a_cancel_is_a_cancel(self):
        self.answers = [procs.Result(-15, "", "", aborted=True)]
        self.assertTrue(asr._listen(["w"]).aborted)
        self.assertEqual(len(self.ran), 1)
        card.take = lambda *_a, **_k: (None, cancel.REASON)
        self.assertTrue(asr._listen(["w"]).aborted)
        self.assertEqual(len(self.ran), 1)

    def test_the_card_is_let_go_when_whisper_cannot_be_started(self):
        def broken(_cmd, **_k):
            raise procs.subprocess.SubprocessError("no")
        procs.run_capture = broken
        with self.assertRaises(procs.subprocess.SubprocessError):
            asr._listen(["w"])
        self.assertEqual(len(self.let_go), 1)


if __name__ == "__main__":
    unittest.main()
