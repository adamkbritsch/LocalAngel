"""The stream gate. Each test names the moment it would have loaded a mid-stream NAS."""

import threading
import unittest

import streamgate as sg


class _FTP(object):
    def __init__(self, names=None, fail=None):
        self.names, self.fail = names or [], fail

    def nlst(self, path):
        if self.fail:
            raise self.fail
        return [path + "/" + n for n in self.names]

    def quit(self):
        pass


def conn(ftp=None, fail=None):
    def c(timeout=None):
        if fail:
            raise fail
        return ftp
    return c


class StreamingTests(unittest.TestCase):
    def test_the_flag_means_streaming(self):
        self.assertTrue(sg.streaming(conn(_FTP(["state.json", "ACTIVE"])))[0])

    def test_no_flag_with_the_guard_present_means_clear(self):
        self.assertFalse(sg.streaming(conn(_FTP(["state.json", "README.md"])))[0])

    def test_an_unreachable_nas_counts_as_streaming(self):
        """2026-10-06: FTP logins timed out while the NAS was mid-stream with its swap full."""
        self.assertTrue(sg.streaming(conn(fail=OSError("timed out")))[0])

    def test_an_unreadable_or_empty_listing_proves_nothing(self):
        self.assertTrue(sg.streaming(conn(_FTP(fail=OSError("550"))))[0])
        self.assertTrue(sg.streaming(conn(_FTP([])))[0])


ON = (lambda: True)   # the Plex throttle, injected: no test may read the live settings file


class WaitTests(unittest.TestCase):
    def test_waits_while_streaming_then_proceeds(self):
        answers = iter([(True, "someone is streaming"), (True, "someone is streaming"), (False, "no stream")])
        waits = []
        ok = sg.wait_for_no_stream(check=lambda: next(answers), sleep=lambda s: None,
                                   on_wait=lambda why, w: waits.append(w), poll=120, enabled=ON)
        self.assertTrue(ok)
        self.assertEqual(waits, [0, 120])

    def test_a_removed_film_stops_waiting(self):
        abort = threading.Event()
        abort.set()
        self.assertFalse(sg.wait_for_no_stream(abort=abort, check=lambda: (True, "x"),
                                               sleep=lambda s: None, enabled=ON))

    def test_with_the_throttle_off_nothing_waits_and_the_nas_is_not_asked(self):
        asked = []
        ok = sg.wait_for_no_stream(check=lambda: asked.append(1) or (True, "x"),
                                   sleep=lambda s: None, enabled=lambda: False)
        self.assertTrue(ok)
        self.assertEqual(asked, [])

    def test_switching_the_throttle_off_mid_wait_is_noticed_within_a_tick(self):
        """Not at the next two-minute check of the flag."""
        state, slept = {"on": True}, []

        def sleep(s):
            slept.append(s)
            if len(slept) == 3:
                state["on"] = False
        ok = sg.wait_for_no_stream(check=lambda: (True, "x"), sleep=sleep, poll=120, tick=5,
                                   enabled=lambda: state["on"])
        self.assertTrue(ok)
        self.assertEqual(sum(slept), 15)

    def test_a_removal_mid_wait_is_noticed_within_a_tick(self):
        abort, slept = threading.Event(), []

        def sleep(s):
            slept.append(s)
            abort.set()
        self.assertFalse(sg.wait_for_no_stream(abort=abort, check=lambda: (True, "x"), sleep=sleep,
                                               poll=120, tick=5, enabled=ON))
        self.assertEqual(slept, [5])


class LastTests(unittest.TestCase):
    def test_the_poll_can_show_what_the_gate_last_saw_without_asking_the_nas(self):
        sg.streaming(conn(_FTP(["state.json", "ACTIVE"])))
        last = sg.last()
        self.assertTrue(last["busy"])
        self.assertEqual(last["why"], "someone is streaming from Plex")
        self.assertIsNotNone(last["at"])
        sg.streaming(conn(_FTP(["state.json"])))
        self.assertFalse(sg.last()["busy"])


class LimiterTests(unittest.TestCase):
    """The in-flight cap: a stream that starts mid-transfer slows it to THROTTLE_BPS (Visionary's
    DV-lane rule), and the answer is cached so the NAS is not asked every two seconds."""

    def _limiter(self, answers, enabled=ON, clock=None, changes=None):
        it = iter(answers)
        self.asked = 0

        def check():
            self.asked += 1
            return next(it)
        t = {"now": 0.0}
        lim = sg.StreamLimiter(check=check, enabled=enabled, cache=30, background=False,
                               clock=clock or (lambda: t["now"]),
                               on_change=(lambda c, w: changes.append((c, w))) if changes is not None else None)
        return lim, t

    def test_a_stream_caps_the_transfer_and_its_end_lifts_the_cap(self):
        changes = []
        lim, t = self._limiter([(True, "someone is streaming from Plex"), (False, "no stream")],
                               changes=changes)
        self.assertEqual(lim(), sg.THROTTLE_BPS)
        t["now"] = 31.0
        self.assertIsNone(lim())
        self.assertEqual(changes, [(True, "someone is streaming from Plex"), (False, None)])

    def test_the_answer_is_cached(self):
        lim, t = self._limiter([(True, "x"), (False, "y")])
        for now in (0.0, 2.0, 10.0, 29.0):
            t["now"] = now
            self.assertEqual(lim(), sg.THROTTLE_BPS)
        self.assertEqual(self.asked, 1)

    def test_with_the_throttle_off_it_never_caps_and_never_asks(self):
        lim, _t = self._limiter([(True, "x")], enabled=lambda: False)
        self.assertIsNone(lim())
        self.assertEqual(self.asked, 0)

    def test_an_unanswerable_check_counts_as_streaming(self):
        lim, _t = self._limiter([sg.streaming(conn(fail=OSError("timed out")))])
        self.assertEqual(lim(), sg.THROTTLE_BPS)

    def test_a_check_that_raises_counts_as_streaming(self):
        def boom():
            raise RuntimeError("worker gone")
        lim = sg.StreamLimiter(check=boom, enabled=ON, background=False)
        self.assertEqual(lim(), sg.THROTTLE_BPS)
        self.assertIn("worker gone", lim.why)

    def test_a_slow_check_never_stalls_the_transfer(self):
        """Review 2026-10-06: an FTP login run inline in the RETR callback stalled the transfer for
        up to a minute per check on a loaded NAS."""
        gate, started = threading.Event(), threading.Event()

        def slow():
            started.set()
            gate.wait(5)
            return True, "someone is streaming from Plex"
        lim = sg.StreamLimiter(check=slow, enabled=ON)
        self.assertIsNone(lim(), "no answer yet: the transfer carries on")
        self.assertTrue(started.wait(2))
        self.assertIsNone(lim(), "still asking: no second check, no stall")
        gate.set()
        for _ in range(200):
            if lim() == sg.THROTTLE_BPS:
                break
            threading.Event().wait(0.01)
        self.assertEqual(lim(), sg.THROTTLE_BPS)

    def test_the_cache_runs_from_when_the_answer_arrived(self):
        t = {"now": 0.0}
        asked = []

        def check():
            asked.append(t["now"])
            t["now"] += 60.0                  # a check that took a minute
            return True, "x"
        lim = sg.StreamLimiter(check=check, enabled=ON, cache=30, background=False,
                               clock=lambda: t["now"])
        lim()
        t["now"] += 5.0
        lim()
        self.assertEqual(asked, [0.0], "a slow check must not be followed straight away by another")


class NoteTests(unittest.TestCase):
    def test_the_note_says_why(self):
        self.assertEqual(sg.throttle_note(True, "someone is streaming from Plex"),
                         "slowed to 25 MB/s for a Plex stream")
        self.assertIn("NAS unreachable", sg.throttle_note(True, "NAS unreachable (timeout) — treated as streaming"))
        self.assertIsNone(sg.throttle_note(False, None))


if __name__ == "__main__":
    unittest.main()
