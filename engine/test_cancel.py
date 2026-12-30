# PARTS 3
"""Cancellation: removing a film stops the pass that is working on it.

(user-dictated 2026-09-24) "If I exit out of a file, then it should cancel any passes that are
happening to that file." Before this, removal took the row out of the queue and left the work
running — the download finished, the scan spent forty minutes on a film nobody wanted, and the map
it wrote came back as a queue row with no work-list entry behind it.

Every side effect is injected, so the whole ordering is exercised without a NAS or a film. The two
real subprocess kills are tested against /bin/sh, which is the only honest way to prove a kill.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import cancel
import pass1
import procs
import runners
import segmap
import worklist

from test_runners import Harness


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.r = cancel.Registry()

    def test_a_token_is_the_same_event_on_every_claim(self):
        self.assertIs(self.r.token("a"), self.r.token("a"))

    def test_cancel_sets_a_live_token(self):
        ev = self.r.token("a")
        self.assertEqual(self.r.cancel("a"), (True, "cancelled the pass in flight"))
        self.assertTrue(ev.is_set())
        self.assertTrue(self.r.is_cancelled("a"))

    def test_cancelling_work_that_is_not_running_creates_nothing(self):
        """THE LEAK THAT WOULD KILL A FUTURE SCAN.

        A cancel that registered a set event for an unknown film would leave it in the table for the
        life of the process, and re-adding that film later would abort its pass the instant it
        started — a removal today silently killing a scan next week."""
        ok, why = self.r.cancel("never-queued")
        self.assertFalse(ok)
        self.assertIn("nothing in flight", why)
        self.assertEqual(self.r.active(), [])
        self.assertFalse(self.r.token("never-queued").is_set(),
                         "a film claimed AFTER a stray cancel must start uncancelled")

    def test_release_drops_the_token_so_the_next_pass_starts_clean(self):
        self.r.token("a")
        self.r.cancel("a")
        self.assertTrue(self.r.release("a"))
        self.assertFalse(self.r.release("a"), "releasing twice is not an error but changes nothing")
        self.assertFalse(self.r.token("a").is_set())

    def test_active_reports_what_holds_a_token(self):
        self.r.token("a")
        self.r.token("b")
        self.r.cancel("b")
        self.assertEqual(self.r.active(), [("a", False), ("b", True)])

    def test_stopped_reads_a_missing_event_as_not_stopped(self):
        self.assertFalse(cancel.stopped(None))
        ev = threading.Event()
        self.assertFalse(cancel.stopped(ev))
        ev.set()
        self.assertTrue(cancel.stopped(ev))

    def test_an_empty_key_is_never_registered(self):
        """`remote_path` is null on a map-derived row, and a token keyed on None would be one shared
        token that any removal could use to cancel any other film's pass."""
        self.assertFalse(self.r.token(None).is_set())
        self.assertEqual(self.r.active(), [])
        self.assertEqual(self.r.cancel(None), (False, "no key"))


class ProcsTests(unittest.TestCase):
    def test_run_capture_kills_a_child_when_the_abort_sets(self):
        ev = threading.Event()
        threading.Timer(0.3, ev.set).start()
        t0 = time.monotonic()
        r = procs.run_capture(["/bin/sh", "-c", "sleep 30"], abort=ev)
        elapsed = time.monotonic() - t0
        self.assertTrue(r.aborted)
        self.assertLess(elapsed, 5.0, "a cancelled child must not be waited out")
        self.assertNotEqual(r.returncode, 0)

    def test_how_long_the_steps_were_held_is_known(self):
        """A pause is no slow work: whoever times a piece takes it off."""
        before = procs.held_seconds()
        self.addCleanup(procs.unfreeze)
        procs.freeze()
        time.sleep(0.2)
        self.assertGreaterEqual(procs.held_seconds() - before, 0.2)     # still held
        procs.freeze()                                                   # asked twice, held once
        time.sleep(0.1)
        procs.unfreeze()
        held = procs.held_seconds() - before
        self.assertTrue(0.3 <= held < 5, held)
        procs.unfreeze()
        time.sleep(0.05)
        self.assertAlmostEqual(procs.held_seconds() - before, held)

    def test_run_capture_still_raises_TimeoutExpired(self):
        """Callers catch subprocess.SubprocessError. Changing the exception would turn every
        timed-out stage into an uncaught crash in the supervisor thread."""
        with self.assertRaises(subprocess.TimeoutExpired):
            procs.run_capture(["/bin/sh", "-c", "sleep 30"], timeout=0.4)

    def test_run_capture_returns_output_unaborted(self):
        r = procs.run_capture(["/bin/sh", "-c", "echo out; echo err 1>&2"])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "out")
        self.assertEqual(r.stderr.strip(), "err")
        self.assertFalse(r.aborted)

    def test_stderr_is_heard_a_line_at_a_time_and_still_returned_whole(self):
        """The child says "two" only once "one" was heard: a first line kept back until the end
        would leave it waiting for good (a clock said 0.53 s for 0.5 on a busy Mac)."""
        folder, heard = tempfile.mkdtemp(), []
        self.addCleanup(shutil.rmtree, folder, True)
        told = os.path.join(folder, "told")

        def on_line(line):
            heard.append(line)
            open(told, "w").close()
        r = procs.run_capture(["/bin/sh", "-c", 'echo one 1>&2; while [ ! -e "$0" ]; do sleep 0.02; '
                               "done; echo two 1>&2; echo out", told], on_line=on_line, timeout=60)
        self.assertEqual(heard, ["one", "two"])
        self.assertEqual((r.returncode, r.stdout, r.stderr, r.aborted), (0, "out\n", "one\ntwo\n", False))

    def test_stdout_can_be_heard_the_same_way(self):
        heard, errs = [], []
        r = procs.run_capture(["/bin/sh", "-c", "echo frame=1; echo oops 1>&2; echo frame=2"],
                              on_stdout=heard.append)
        self.assertEqual(heard, ["frame=1", "frame=2"])
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "frame=1\nframe=2\n", "oops\n"))
        r = procs.run_capture(["/bin/sh", "-c", "echo a; echo b 1>&2"],
                              on_stdout=heard.append, on_line=errs.append)
        self.assertEqual((heard[-1], errs), ("a", ["b"]))

    def test_what_is_only_heard_is_not_kept(self):
        heard = []
        r = procs.run_capture(["/bin/sh", "-c", "echo a; echo b; echo c 1>&2"], on_stdout=heard.append, keep_stdout=False)
        self.assertEqual((heard, r.returncode, r.stdout, r.stderr), (["a", "b"], 0, "", "c\n"))

    def test_a_byte_that_is_no_text_neither_hangs_the_child_nor_raises(self):
        """A film's own title can hold one, and ffmpeg prints it. Its reader stopped there, and the child
        then waited for good on a pipe nobody emptied."""
        cmd = ["/bin/sh", "-c", "printf 'Am\\351lie\\n' 1>&2; i=0; while [ $i -lt 3000 ]; do "
               "echo 0123456789012345678901234567890123456789012345678901234567890123456789 1>&2; i=$((i+1)); done"]
        for kw in ({}, {"on_line": lambda line: None}):
            r = procs.run_capture(cmd, timeout=20, **kw)
            self.assertEqual((r.returncode, r.stderr[:3], r.stderr.count("\n")), (0, "Am\ufffd"[:3], 3001))

    def test_a_listener_that_raises_never_stops_the_child_being_read(self):
        def boom(line):
            raise RuntimeError("readout")
        r = procs.run_capture(["/bin/sh", "-c", "echo a 1>&2; echo b 1>&2; exit 4"], on_line=boom)
        self.assertEqual((r.returncode, r.stderr), (4, "a\nb\n"))

    def test_a_listened_child_is_still_killed_by_the_abort_and_by_the_clock(self):
        ev = threading.Event()
        threading.Timer(0.3, ev.set).start()
        t0 = time.monotonic()
        r = procs.run_capture(["/bin/sh", "-c", "echo up 1>&2; sleep 30"], abort=ev,
                              on_line=lambda line: None)
        self.assertTrue(r.aborted)
        self.assertEqual(r.stderr, "up\n")
        self.assertLess(time.monotonic() - t0, 5.0)
        with self.assertRaises(subprocess.TimeoutExpired):
            procs.run_capture(["/bin/sh", "-c", "sleep 30"], timeout=0.4, on_line=lambda line: None)

    def test_megabytes_on_both_pipes_do_not_wedge_a_listened_child(self):
        r = procs.run_capture(["/bin/sh", "-c",
                               "i=0; while [ $i -lt 3000 ]; do "
                               "echo 0123456789012345678901234567890123456789012345678901234567890123456789; "
                               "echo 0123456789012345678901234567890123456789012345678901234567890123456789 1>&2; "
                               "i=$((i+1)); done"], on_line=lambda line: None, timeout=60)
        self.assertEqual((r.returncode, len(r.stdout), len(r.stderr)), (0, 3000 * 71, 3000 * 71))

    def test_the_watchdog_kills_every_process_it_was_given(self):
        """Pass 2's encode is ffmpeg piped into x265. Killing one end leaves the other blocked on a
        pipe that will never move again."""
        ps = [subprocess.Popen(["/bin/sh", "-c", "sleep 30"]) for _ in range(2)]
        ev = threading.Event()
        stop = procs.watchdog(ps, ev)
        ev.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and any(p.poll() is None for p in ps):
            time.sleep(0.05)
        stop()
        self.assertEqual([p.poll() is not None for p in ps], [True, True])

    def test_a_pause_ends_the_child_that_holds_the_graphics_card(self):
        """A stopped child still holds what it held, and the describing model holds 9 GB of
        the 16 the AI session wants 12 of (found 2026-12-28): a session could not load while
        we waited for it. So that child is ended and says so, and its neighbour is stopped."""
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        user, other = subprocess.Popen(sleeper), subprocess.Popen(sleeper)
        stops = [procs.watchdog(user, None, card=True), procs.watchdog(other, None)]
        try:
            self.assertEqual(procs.freeze(), 2)
            user.wait(timeout=5)
            self.assertTrue(procs.gave_way(user))
            self.assertIsNone(other.poll())
            self.assertFalse(procs.gave_way(other))
            # and one started while the pause is on never gets as far as the card
            late = subprocess.Popen(sleeper)
            stops.append(procs.watchdog(late, None, card=True))
            late.wait(timeout=5)
            self.assertTrue(procs.gave_way(late))
        finally:
            procs.unfreeze()
            for k in (user, other):
                procs.terminate(k)
            for stop in stops:
                stop()

    def test_a_child_started_as_the_pause_ends_is_not_left_stopped(self):
        """The pause could end between "is there one" and the stop, and nothing woke that child until
        the next session had come and gone (bug read 2026-12-29)."""
        stop_one, ended = procs._stop_one, []

        def slowly(p):
            t = threading.Thread(target=procs.unfreeze)
            t.start()
            t.join(0.5)
            ended.append(t)
            return stop_one(p)
        child = None
        procs.freeze()
        try:
            with mock.patch.object(procs, "_stop_one", slowly):
                child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
                stop = procs.watchdog(child, None)
            ended[0].join(5)
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(child.pid)], capture_output=True,
                                   text=True).stdout.strip()
            self.assertTrue(state and not state.startswith("T"), state)
        finally:
            procs.unfreeze()
            procs.terminate(child)
            stop()

    def _captured(self, script, **kw):
        """run_capture on a thread, so the pause can land while it waits: (thread, results)."""
        got = []
        t = threading.Thread(target=lambda: got.append(
            procs.run_capture([sys.executable, "-c", script], **kw)))
        t.start()
        until = time.monotonic() + 5
        while not procs._LIVE and time.monotonic() < until:
            time.sleep(0.01)
        return t, got

    def test_a_pause_ends_a_captured_child_that_holds_the_cards_memory(self):
        """whisper is started through run_capture, and frozen it kept 1.9 GB of the 15 the
        Ally's chat model needs (its answers stopped halfway, 2026-12-28). Listened to or not,
        it is ended, and the caller is told why it has no answer."""
        for kw in ({}, {"on_line": lambda line: None}):
            t, got = self._captured("import time; time.sleep(30)", card=True, **kw)
            try:
                self.assertEqual(procs.freeze(), 1)
                t.join(10)
                self.assertFalse(t.is_alive(), "still waiting for a child that was only stopped")
                self.assertTrue(got[0].gave_way)
                self.assertFalse(got[0].aborted)
            finally:
                procs.unfreeze()
                t.join(10)

    HOLD = "import time; held = bytearray(%d * 1048576); held[::4096] = b'x' * len(held[::4096]); "

    def test_a_pause_leaves_little_memory_with_what_is_only_stopped(self):
        """The local AI needs the machine's memory as much as the card's, and two chats were refused
        for 1.4 and 1.7 GB of it, held by steps that stood still (2026-12-28). The heaviest are
        ended until what is left is little; the small ones are only stopped."""
        big, small = (subprocess.Popen([sys.executable, "-c", self.HOLD % n + "print(1, flush=True); time.sleep(30)"],
                                       stdout=subprocess.PIPE) for n in (procs.KEEP_MIB + 100, 20))
        stops = [procs.watchdog(big, None, again=True), procs.watchdog(small, None, again=True)]
        try:
            for k in (big, small):
                k.stdout.readline()
            self.assertGreater(procs.memory_mib(big.pid), procs.KEEP_MIB)
            self.assertLess(procs.memory_mib(small.pid), procs.KEEP_MIB)
            self.assertEqual(procs.freeze(), 2)
            self.assertIsNotNone(big.poll())
            self.assertTrue(procs.gave_way(big))
            self.assertIsNone(small.poll())
        finally:
            procs.unfreeze()
            for k in (big, small):
                procs.terminate(k)
                k.stdout.close()
            for stop in stops:
                stop()

    def test_a_session_does_not_wait_for_one_that_cannot_answer(self):
        """A worker in the middle of a long sum hears a SIGTERM only when it is done with it. The voice worker
        had five seconds to, and a session asks for its memory once (2026-12-29)."""
        deaf = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                                 "print(1, flush=True); time.sleep(30)"], stdout=subprocess.PIPE)
        stop = procs.watchdog(deaf, None, card=True)
        try:
            deaf.stdout.readline()
            t0 = time.monotonic()
            procs.freeze()
            self.assertLess(time.monotonic() - t0, 2.0)
            self.assertIsNotNone(deaf.poll())
            self.assertTrue(procs.gave_way(deaf))
        finally:
            procs.unfreeze()
            procs.terminate(deaf)
            deaf.stdout.close()
            stop()

    def test_small_ones_count_together(self):
        """The session sees the sum: four readers of 120 MB each are half a gigabyte."""
        each = [(n, n) for n in range(4)]
        self.assertEqual(procs.too_much(each, {0: 120, 1: 130, 2: 110, 3: 90}, 300), [1, 0])
        self.assertEqual(procs.too_much(each, {0: 100, 1: 100}, 300), [])
        self.assertEqual(procs.too_much([(0, "pair"), (1, "pair"), (2, 2)], {0: 250, 1: 100, 2: 290}, 300),
                         ["pair"])

    def test_one_that_nobody_would_ask_again_is_only_stopped(self):
        p = subprocess.Popen([sys.executable, "-c", self.HOLD % (procs.KEEP_MIB + 100)
                              + "print(1, flush=True); time.sleep(30)"], stdout=subprocess.PIPE)
        stop = procs.watchdog(p, None)
        try:
            p.stdout.readline()
            self.assertEqual(procs.freeze(), 1)
            self.assertIsNone(p.poll())
        finally:
            procs.unfreeze()
            procs.terminate(p)
            p.stdout.close()
            stop()

    def test_a_pair_is_ended_together(self):
        """x265 holds the memory, and the decoder that feeds it is nothing without it."""
        big, small = (subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]) for _ in range(2))
        stop = procs.watchdog([big, small], None, again=True)
        try:
            with mock.patch.object(procs, "memory_mib", lambda pid: procs.KEEP_MIB + 100.0 if pid == big.pid else 1.0):
                self.assertEqual(procs.freeze(), 2)
            small.wait(5)
            self.assertTrue(procs.gave_way(big) and procs.gave_way(small))
        finally:
            procs.unfreeze()
            for k in (big, small):
                procs.terminate(k)
            stop()

    def test_a_command_that_was_ended_for_its_memory_is_run_again_by_itself(self):
        """Nobody who asked for it need know: it stands still until the session is over, then runs
        from its beginning, and its answer is the whole one.

        How much it holds is said here and not weighed (the test above weighs): with other suites beside
        this one the Mac once said too little, and the child was only stopped (2026-12-29)."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(procs, "memory_mib", return_value=procs.KEEP_MIB + 100.0):
            log = os.path.join(tmp, "log")
            t, got = self._captured(
                "import os, time\nopen(%r, 'a').write('x')\n"
                "if os.path.getsize(%r) == 1:\n    open(%r, 'w').close()\n    time.sleep(30)\nprint('whole')"
                % (log, log, log + ".held"), timeout=20)
            until = time.monotonic() + 10
            while not os.path.exists(log + ".held") and time.monotonic() < until:
                time.sleep(0.01)
            try:
                self.assertEqual(procs.freeze(), 1)
                t.join(1.5)
                self.assertTrue(t.is_alive(), "it was not asked again, or it ran through the session")
            finally:
                procs.unfreeze()
                t.join(15)
            self.assertEqual((got[0].returncode, got[0].stdout.strip(), got[0].gave_way), (0, "whole", False))
            self.assertEqual(os.path.getsize(log), 2)

    def test_a_film_stopped_while_its_command_waits_to_run_again_stops(self):
        ev = threading.Event()
        t, got = self._captured(self.HOLD % (procs.KEEP_MIB + 100) + "time.sleep(30)", abort=ev)
        until = time.monotonic() + 10
        while time.monotonic() < until and not [p for p in procs._LIVE if procs.memory_mib(p.pid) > procs.KEEP_MIB]:
            time.sleep(0.02)
        try:
            procs.freeze()
            ev.set()
            t.join(12)
            self.assertFalse(t.is_alive())
            self.assertTrue(got[0].aborted)
        finally:
            procs.unfreeze()

    def test_a_picture_is_read_through_the_same_door(self):
        r = procs.run_capture([sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes([0, 255, 10]))"],
                              text=False)
        self.assertEqual(r.stdout, b"\x00\xff\n")

    @staticmethod
    def _standing():
        """Are all of procs' live children stopped, as the system sees them?"""
        with procs._LIVE_LOCK:
            pids = [str(p.pid) for p in procs._LIVE]
        got = subprocess.run(["ps", "-o", "stat=", "-p", ",".join(pids)], stdout=subprocess.PIPE,
                             text=True).stdout.split()
        return bool(got) and all(x.startswith("T") for x in got)

    def test_a_captured_child_that_does_not_use_the_card_is_only_stopped(self):
        """The child ends when a file appears, so it can end only by running: stopped, it does not
        see the file. (A child that slept 0.6 s was over before the pause on a busy machine.)"""
        with tempfile.TemporaryDirectory() as tmp:
            go, here = os.path.join(tmp, "go"), os.path.join(tmp, "here")
            t, got = self._captured("import os, time\nopen(%r, 'w').close()\n"
                                    "while not os.path.exists(%r): time.sleep(0.02)\n"
                                    "print('whole')" % (here, go))
            # Python on a Mac starts itself a second time, and a stop that lands in that moment
            # is lost (1 run in 20 on a busy machine): not before the child's own code runs.
            until = time.monotonic() + 10
            while not os.path.exists(here) and time.monotonic() < until:
                time.sleep(0.01)
            try:
                self.assertEqual(procs.freeze(), 1)
                # The signal is sent, and the child stops when it is next looked at: on a machine
                # with forty things to do it had time to see the file first.
                until = time.monotonic() + 10
                while not self._standing() and time.monotonic() < until:
                    time.sleep(0.02)
                open(go, "w").close()
                t.join(1.0)
                self.assertTrue(t.is_alive(), "it should be standing still")
            finally:
                open(go, "w").close()
                procs.unfreeze()
                t.join(10)
        self.assertEqual((got[0].returncode, got[0].stdout.strip(), got[0].gave_way),
                         (0, "whole", False))

    def _watched(self, code, seconds, stuck=1.0):
        """Is a child running `code` ended as stuck within `seconds`?"""
        p = subprocess.Popen([sys.executable, "-c", code])
        self.addCleanup(lambda: p.poll() is None and p.kill())
        stop = procs.watchdog(p, None, stuck=stuck)
        try:
            p.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            pass
        stop()
        return procs.was_stuck(p)

    def test_a_child_that_does_nothing_at_all_is_ended(self):
        """Live-caught 2026-12-29: x265 slept for good after its last frame and the render with it."""
        self.assertTrue(self._watched("import time; time.sleep(60)", 15))

    def test_a_child_at_work_is_not(self):
        self.assertFalse(self._watched("while True: pass", 4))

    def test_nor_is_one_that_an_ai_session_holds(self):
        self.addCleanup(procs.unfreeze)
        procs.freeze()
        self.assertFalse(self._watched("import time; time.sleep(60)", 4))

    def test_nor_is_one_whose_work_cannot_be_read(self):
        with mock.patch.object(procs, "cpu_seconds", return_value=None):
            self.assertFalse(self._watched("import time; time.sleep(60)", 4))

    def test_the_processor_time_of_a_child_is_read(self):
        used, until, more = procs.cpu_seconds(os.getpid()), time.time() + 60, 0
        while more <= 0.3 and time.time() < until:      # a second and a bit was too little on a Mac busy with suites
            for _ in range(200000):
                pass
            more = procs.cpu_seconds(os.getpid()) - used
        self.assertGreater(more, 0.3)
        self.assertIsNone(procs.cpu_seconds(2 ** 22 + 12345))

    def test_the_watchdog_is_free_when_there_is_nothing_to_watch(self):
        p = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
        before = threading.active_count()
        stop = procs.watchdog(p, None)
        self.assertEqual(threading.active_count(), before, "abort=None must not start a thread")
        stop()
        p.wait()


class Pass1EntryTests(unittest.TestCase):
    def test_an_already_cancelled_scan_never_opens_the_file(self):
        ev = threading.Event()
        ev.set()
        sm, report = pass1.run("/nonexistent/film.mkv", abort=ev)
        self.assertIsNone(sm)
        self.assertTrue(report.get("cancelled"))
        self.assertEqual(report.get("error"), cancel.REASON)

    def test_a_cancelled_report_is_not_shaped_like_a_failure(self):
        """`_cancelled` fills `error` as well, so the existing callers that only read that key still
        print something true — but `cancelled` is what decides whether a film gets marked failed."""
        _sm, report = pass1._cancelled()
        self.assertEqual(report, {"error": "cancelled", "cancelled": True})


class SupervisorCancelTests(Harness):
    def tearDown(self):
        for key, _set in cancel.active():
            cancel.release(key)
        Harness.tearDown(self)

    def _item(self, path="/Media/Movies/a.mkv"):
        self._queue((path, None, "PG"))
        return path

    def test_the_download_is_handed_the_token(self):
        seen = {}

        def _dl(path, into, abort=None):
            seen["abort"] = abort
            os.makedirs(into, exist_ok=True)
            local = os.path.join(into, os.path.basename(path))
            open(local, "w").write("x")
            return True, local, "downloaded"

        path = self._item()
        s = self._sup()
        s._download = _dl
        s.tick()
        self.assertIsNotNone(seen.get("abort"), "a download with no token cannot be cancelled")
        self.assertIs(seen["abort"], cancel._DEFAULT._tokens.get(path, seen["abort"]))

    def test_a_cancelled_download_is_not_a_failure(self):
        path = self._item()
        s = self._sup()

        def _dl(remote, into, abort=None):
            cancel.cancel(remote)
            return False, None, "aborted mid-download"

        s._download = _dl
        kind, detail = s.tick()
        self.assertEqual(kind, "pass1")
        self.assertIn("cancelled", detail)
        self.assertIn("pass1_cancelled", [k for k, _d in self.events])
        self.assertEqual(self.scans, [], "a cancelled download must not go on to scan")
        wl, _why = worklist.load(worklist.list_path(self.tmp))
        self.assertEqual([i.get("failed") for i in wl["items"]], [None],
                         "the film is gone from the queue, not broken")

    def test_a_cancelled_scan_writes_no_map_and_no_batch_record(self):
        path = self._item()

        def _scan(local, tier, abort=None):
            self.scans.append((local, tier))
            return None, {"error": cancel.REASON, "cancelled": True}

        s = self._sup(scan=_scan)
        kind, detail = s.tick()
        self.assertEqual(kind, "pass1")
        self.assertIn("cancelled", detail)
        self.assertEqual(s.load_maps(), {},
                         "a map for a removed film is exactly the orphan queue row this fixes")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "batches")),
                         "a fraction of a film must not land in the medians")

    def test_a_removal_during_the_download_stops_the_scan(self):
        """THE WINDOW THE TOKEN CANNOT COVER. The abort event handles the transfer itself; this is a
        removal that lands between the download finishing and the scan starting."""
        path = self._item()

        def _dl(remote, into, abort=None):
            wl, _why = worklist.load(worklist.list_path(self.tmp))
            worklist.remove(wl, remote)
            worklist.save(wl, worklist.list_path(self.tmp), "t")
            os.makedirs(into, exist_ok=True)
            local = os.path.join(into, os.path.basename(remote))
            open(local, "w").write("x")
            return True, local, "downloaded"

        s = self._sup()
        s._download = _dl
        kind, detail = s.tick()
        self.assertEqual((kind, "cancelled" in detail), ("pass1", True))
        self.assertEqual(self.scans, [])

    def test_the_token_is_released_even_when_the_pass_raises(self):
        path = self._item()

        def _scan(local, tier, abort=None):
            raise ValueError("boom")

        self._sup(scan=_scan).tick()
        self.assertEqual(cancel.active(), [],
                         "a token outliving its pass would cancel the film's next attempt")

    def test_a_cancelled_render_leaves_the_map_resumable(self):
        """Not `failed`. Removal archived the map; if it is ever restored, reconcile resets
        pass2_running and the resumable segment directory picks the render up where it stopped."""
        self._map("f1", "ready_for_pass_2")
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))

        def _render(local, sm, remote_dir, abort=None):
            return None, {"error": cancel.REASON, "cancelled": True}

        s = self._sup(render=_render)
        kind, detail = s.tick()
        self.assertEqual((kind, "cancelled" in detail), ("pass2", True))
        sm = s.load_maps()["f1"]
        self.assertEqual(sm["state"], "pass2_running")
        self.assertIn("pass2_cancelled", [k for k, _d in self.events])


class LeaseRenewalTests(Harness):
    """The lease has to outlast the pass (live-caught 2026-09-24)."""

    def test_the_lease_is_renewed_while_the_pass_runs(self):
        self._queue(("/Media/Movies/a.mkv", None, "PG"))
        seen = threading.Event()

        def _scan(local, tier, abort=None):
            seen.wait(2.0)
            return None, {"error": "stop here"}

        s = self._sup(scan=_scan, lease_renew_seconds=0.05)
        s.tick()
        takes = [w for k, w in self.leases if k == "take"]
        self.assertGreater(len(takes), 1,
                           "a 900 s TTL against a 90-minute pass means Visionary resumes mid-scan")
        # ...and the log says so ONCE: an unchanged answer every renewal buried the runner log's real
        # events (review 2026-10-07). The renewals are counted above, in the takes.
        lease_lines = [k for k, _d in self.events if k in ("lease", "lease_renewed")]
        self.assertEqual(lease_lines, ["lease"])

    def test_the_renewer_stops_before_the_release(self):
        """A renewal landing after the release would hold Visionary with nothing running."""
        self._queue(("/Media/Movies/a.mkv", None, "PG"))
        s = self._sup(scan=lambda l, t, abort=None: (None, {"error": "x"}),
                      lease_renew_seconds=0.05)
        s.tick()
        time.sleep(0.3)
        kinds = [k for k, _w in self.leases]
        self.assertEqual(kinds[-1], "release")
        self.assertNotIn("take", kinds[kinds.index("release"):][1:])

    def test_a_refused_lease_starts_no_renewer(self):
        """Visionary may be absent or may refuse. Renewing a lease that was never granted would be a
        loopback POST every 450 s for the length of the pass, for nothing."""
        self._queue(("/Media/Movies/a.mkv", None, "PG"))
        s = self._sup(scan=lambda l, t, abort=None: (None, {"error": "x"}),
                      lease_renew_seconds=0.05)
        s._take_lease = lambda why: (False, "visionary refused")
        before = threading.active_count()
        s.tick()
        time.sleep(0.2)
        self.assertEqual(threading.active_count(), before)
        self.assertNotIn("lease_renewed", [k for k, _d in self.events])


class SweepTests(Harness):
    def test_a_staged_film_that_nothing_queued_is_swept(self):
        """5.24 GB of a 31.65 GB episode sat in scratch/in after the app was relaunched
        mid-download on 2026-09-24, and nothing in the system would ever have removed it."""
        self._queue(("/Media/Movies/keep.mkv", None, "PG"))
        indir = os.path.join(self.tmp, "scratch", "in")
        os.makedirs(indir)
        for name in ("keep.mkv", "orphan.mkv"):
            open(os.path.join(indir, name), "w").write("x" * 10)
        freed = self._sup().sweep_downloads()
        self.assertEqual([os.path.basename(p) for p, _b in freed], ["orphan.mkv"])
        self.assertTrue(os.path.exists(os.path.join(indir, "keep.mkv")),
                        "a queued film's partial download is its own business")
        self.assertEqual([k for k, _d in self.events], ["swept"])

    def test_the_sweep_reports_what_it_freed(self):
        indir = os.path.join(self.tmp, "scratch", "in")
        os.makedirs(indir)
        open(os.path.join(indir, "a.mkv"), "w").write("x" * 7)
        self._sup().sweep_downloads()
        detail = dict(self.events)["swept"]
        self.assertEqual((detail["files"], detail["freed_bytes"]), (1, 7))

    def test_a_missing_scratch_directory_is_not_an_error(self):
        self.assertEqual(self._sup().sweep_downloads(), [])

    def test_reconcile_sweeps(self):
        indir = os.path.join(self.tmp, "scratch", "in")
        os.makedirs(indir)
        open(os.path.join(indir, "orphan.mkv"), "w").write("x")
        self._sup().reconcile()
        self.assertFalse(os.path.exists(os.path.join(indir, "orphan.mkv")))

    def test_a_file_something_has_open_is_kept(self):
        """"Not queued" is not "not in use". A Pass 1 run outside the supervisor reads its source
        from scratch/in too, and pressing Activate would have unlinked it mid-decode."""
        indir = os.path.join(self.tmp, "scratch", "in")
        os.makedirs(indir)
        for name in ("in_use.mkv", "stray.mkv"):
            open(os.path.join(indir, name), "w").write("x")
        s = self._sup(is_open=lambda p: p.endswith("in_use.mkv"))
        freed = s.sweep_downloads()
        self.assertEqual([os.path.basename(p) for p, _b in freed], ["stray.mkv"])
        self.assertTrue(os.path.exists(os.path.join(indir, "in_use.mkv")))
        self.assertEqual(dict(self.events)["sweep_kept_open"], {"files": ["in_use.mkv"]})

    def test_the_real_lsof_check_keeps_a_file_this_process_holds_open(self):
        indir = os.path.join(self.tmp, "scratch", "in")
        os.makedirs(indir)
        p = os.path.join(indir, "held.mkv")
        open(p, "w").write("x")
        with open(p) as _held:
            self.assertEqual(self._sup().sweep_downloads(), [])
            self.assertTrue(os.path.exists(p))
        self.assertEqual([os.path.basename(q) for q, _b in self._sup().sweep_downloads()],
                         ["held.mkv"], "once it is let go, the next sweep takes it")

    def test_a_directory_in_scratch_is_left_alone(self):
        indir = os.path.join(self.tmp, "scratch", "in")
        os.makedirs(os.path.join(indir, "somedir"))
        self._sup().sweep_downloads()
        self.assertTrue(os.path.isdir(os.path.join(indir, "somedir")))


class FileIsOpenTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.close(fd)

    def tearDown(self):
        os.unlink(self.path)

    def test_a_closed_file_is_not_open(self):
        self.assertFalse(runners.file_is_open(self.path))

    def test_a_file_held_open_is_open(self):
        with open(self.path):
            self.assertTrue(runners.file_is_open(self.path))

    def test_no_lsof_means_keep_it(self):
        """Fails toward open: keeping a stray costs disk, unlinking one in use loses a file."""
        self.assertTrue(runners.file_is_open(self.path, lsof="/nonexistent/lsof"))


class EveryStepGivesWayTests(unittest.TestCase):
    """No step of a film may keep the machine's memory from a local AI session (2026-12-29)."""

    @classmethod
    def setUpClass(cls):
        import versions
        cls.d = tempfile.mkdtemp()
        cls.src = os.path.join(cls.d, "s.mkv")
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=s=320x180:r=25:d=2", "-c:v", "libx265", "-pix_fmt", "yuv420p10le",
                        "-x265-params", "log-level=error", cls.src], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def during(self, work):
        """`work` started while a session is on: it must stand still, and be whole after it."""
        got = []
        t = threading.Thread(target=lambda: got.append(work()))
        procs.freeze()
        try:
            t.start()
            t.join(1.5)
            self.assertTrue(t.is_alive(), "it ran through the session")
        finally:
            procs.unfreeze()
            t.join(30)
        return got[0]

    def test_the_gates_that_look_at_the_picture_stand_still_too(self):
        """They started their decoders themselves, so no session ever stopped them."""
        import edgeqc
        import maskqc
        self.assertEqual(len(self.during(lambda: edgeqc._read(self.src, 5, 2, "25/1", edgeqc.FFMPEG, 60))), 2)
        got = self.during(lambda: maskqc._read_frame(
            maskqc.FFMPEG, self.src, [{"seconds": 0.4, "point": (0.5, 0.5)}], (320, 180, 0, 0), 320, 180, 10, 60))
        self.assertEqual(len(got), 1)

    def test_a_film_stopped_in_the_last_look_is_stopped_and_not_wrong(self):
        """The reading that was cut off has no picture, and that is no proof against the edition."""
        import edgeqc
        ev = threading.Event()

        def read(path, frame, count):
            ev.set()
            return []
        ok, report = edgeqc.check(self.src, self.src, [(0, 20)], "25/1", 50, read=read, abort=ev)
        self.assertFalse(ok)
        self.assertTrue(report.get("cancelled"), report)

    def test_and_so_do_the_readers_that_count_and_look_for_keyframes(self):
        import render
        self.assertEqual(self.during(lambda: render.source_frame_count(self.src)), 50)
        self.during(lambda: render.unjoinable(self.src))

    def begun(self, log):
        """The first helper is at work: its "x" is IN the file. The file alone is there a moment earlier, and a helper
        ended in that gap leaves none, so the second took itself for the first (seen on a busy Mac, 2026-12-29)."""
        return lambda: os.path.exists(log) and os.path.getsize(log) > 0

    def ended_once(self, work, ready):
        """`work` is running when a session starts, and every child it has is too much. What is started anew has to stand
        still until the session is over. The helpers written here wait for the file `go` before they answer: one that is
        through before it can be stopped does no harm in the engine, and here it looked like one nobody stopped."""

        def standing():
            new = [p for p in list(procs._LIVE) if p not in kids]
            return bool(new) and all(subprocess.run(["ps", "-o", "state=", "-p", str(p.pid)], stdout=subprocess.PIPE)
                                     .stdout.strip().startswith(b"T") for p in new)
        got, keep = [], procs.KEEP_MIB
        t = threading.Thread(target=lambda: got.append(work()))
        procs.KEEP_MIB = 0
        try:
            t.start()
            until = time.monotonic() + 10
            while not ready() and time.monotonic() < until:
                time.sleep(0.01)
            kids = list(procs._LIVE)
            procs.freeze()
            self.assertTrue(kids and all(procs.gave_way(k) for k in kids), kids)
            until = time.monotonic() + 10
            while t.is_alive() and not standing() and time.monotonic() < until:
                time.sleep(0.02)
            self.assertTrue(t.is_alive() and standing(), "it gave up, or went on through the session")
        finally:
            open(os.path.join(self.d, "go"), "w").close()
            procs.KEEP_MIB = keep
            procs.unfreeze()
            t.join(30)
        return got[0]

    def test_a_count_and_a_look_that_were_ended_are_made_anew(self):
        """Half a stream has fewer pictures, and a film would be taken for that much shorter."""
        import render
        raw = os.path.join(self.d, "raw.hevc")
        with open(raw, "wb") as f:
            subprocess.run(render.build_es_command(render.FFMPEG, self.src), stdout=f, check=True)
        for name, ask, want in (("count", lambda: render.source_frame_count(self.src), 50),
                                ("look", lambda: len(render._kinds_of(["x"], 1 << 30, None)), 50)):
            log, go = os.path.join(self.d, name), os.path.join(self.d, "go")
            if os.path.exists(go):
                os.unlink(go)
            code = ("import os, sys, time\nopen(%r, 'a').write('x')\nw = open(%r, 'rb').read()\n"
                    "first = os.path.getsize(%r) == 1\nsys.stdout.buffer.write(w[:len(w) // 2] if first else w)\n"
                    "sys.stdout.buffer.flush()\nif first: time.sleep(30)\n"
                    "while not os.path.exists(%r): time.sleep(0.02)" % (log, raw, log, go))
            argv, real = [sys.executable, "-c", code], subprocess.Popen
            with mock.patch.object(render, "build_es_command", lambda *a: argv), \
                    mock.patch.object(render.subprocess, "Popen",
                                      lambda cmd, **kw: real(argv if cmd == ["x"] else cmd, **kw)):
                self.assertEqual(self.ended_once(ask, self.begun(log)), want, name)
            self.assertEqual(os.path.getsize(log), 2, name)

    def test_a_stretch_whose_encoder_was_ended_is_encoded_again(self):
        import pass2
        import render
        out = os.path.join(self.d, "seg.hevc")
        ok, why = self.ended_once(
            lambda: pass2.encode_segment(self.src, 0, 50, None, out, "25/1", [], (320, 180), None, None),
            lambda: len(procs._LIVE) == 2)
        self.assertTrue(ok, why)
        self.assertEqual(render.hevc_frame_count(out), 50)
        self.assertFalse(os.path.exists(out + ".part"))

    def test_a_worker_that_was_ended_is_asked_again(self):
        import worker
        marks = {"run_ocr": "OCR", "run_detect": None, "run_embed": "EMBEDDINGS", "run_caption": "CAPTIONS",
                 "run_faces": "FACES", "run_audio": "AUDIO_EVENTS"}
        args = {"run_ocr": ([], "o"), "run_detect": ("f", "o", 1), "run_embed": ("f", "o"),
                "run_caption": ("s", "o"), "run_faces": ("f", "c", "m", "o"), "run_audio": ("w", "m", "o")}
        builders = {"run_ocr": "build_ocr_command", "run_detect": "build_detect_command",
                    "run_embed": "build_embed_command", "run_caption": "build_caption_command",
                    "run_faces": "build_faces_command", "run_audio": "build_audio_command"}
        for name in sorted(marks):
            log, go = os.path.join(self.d, name), os.path.join(self.d, "go")
            if os.path.exists(go):
                os.unlink(go)
            code = ("import os, time\nopen(%r, 'a').write('x')\n"
                    "if os.path.getsize(%r) == 1: time.sleep(30)\n"
                    "while not os.path.exists(%r): time.sleep(0.02)\nprint(%r)"
                    % (log, log, go, "%s out" % marks[name] if marks[name] else ""))
            was = getattr(worker, builders[name])
            setattr(worker, builders[name], lambda *a, **k: [sys.executable, "-c", code])
            try:
                ok, why = self.ended_once(lambda: getattr(worker, name)(*args[name]),
                                          self.begun(log))
            finally:
                setattr(worker, builders[name], was)
            self.assertTrue(ok, "%s: %s" % (name, why))
            self.assertEqual(os.path.getsize(log), 2, name)


class ManyFilesTests(unittest.TestCase):
    """mkvmerge has every piece of a picture open at once: Pulp Fiction has 293, and a process on a Mac may have 256
    (2026-12-30: "The file could not be opened for reading: open file error", and no film)."""

    def ask(self, soft, hard, wanted):
        """(what allow_files says, how many are allowed then), in a process that may have `soft` open."""
        code = ("import resource, procs; h = resource.getrlimit(resource.RLIMIT_NOFILE)[1]; "
                "resource.setrlimit(resource.RLIMIT_NOFILE, (%d, %s)); ok = procs.allow_files(%d); "
                "print(ok, resource.getrlimit(resource.RLIMIT_NOFILE)[0])" % (soft, hard or "h", wanted))
        return subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, universal_newlines=True,
                              cwd=os.path.dirname(os.path.abspath(procs.__file__))).stdout.split()

    def test_as_many_as_are_needed_are_allowed_and_never_fewer_than_before(self):
        said, now = self.ask(64, None, 400)
        self.assertEqual(said, "True")
        self.assertGreaterEqual(int(now), 400)
        self.assertEqual(self.ask(512, None, 400), ["True", "512"])

    def test_a_limit_nobody_may_raise_is_said(self):
        self.assertEqual(self.ask(64, 128, 400), ["False", "128"])


if __name__ == "__main__":
    unittest.main()
