"""The shared graphics card (card.py). No card, no systemd and no real lock file here: every
reading is handed in, except the flock, which is the real one on a file of the test's own."""

import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import cancel
import card
import procs


class SessionTests(unittest.TestCase):
    """Found 2026-12-28: a session answers on 11435 only once its model is LOADED, and it could
    not load while a paused child of ours held 9 of the card's 16 GB."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def unit(self, text):
        p = card.session_procs_path(1000, root=self.root)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def test_a_process_in_the_units_group_is_a_session(self):
        self.assertFalse(card.session_in_use(self.root, 1000))      # no such unit
        self.unit("")
        self.assertFalse(card.session_in_use(self.root, 1000))      # a unit that has ended
        self.unit("1372698\n")
        self.assertTrue(card.session_in_use(self.root, 1000))
        self.assertFalse(card.session_in_use(self.root, 1001))      # another user's

    def test_the_path_is_the_one_systemd_keeps(self):
        self.assertEqual(card.session_procs_path(1000),
                         "/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/"
                         "llama-server.service/cgroup.procs")


class RoomTests(unittest.TestCase):
    def test_free_memory_is_read_off_the_first_card(self):
        self.assertEqual(card.parse_free("15138\n"), 15138)
        self.assertEqual(card.parse_free("900\n15138\n"), 900)
        self.assertIsNone(card.parse_free("[N/A]\n"))
        self.assertIsNone(card.parse_free(""))
        self.assertIsNone(card.parse_free(None))
        self.assertIn("--query-gpu=memory.free", card.build_free_command())

    def test_a_machine_with_no_such_card_has_no_reading(self):
        def absent(*_a, **_k):
            raise OSError("no such file")
        self.assertIsNone(card.free_mib(run=absent))

        class _R(object):
            returncode, stdout = 9, "NVIDIA-SMI has failed"
        self.assertIsNone(card.free_mib(run=lambda *a, **k: _R()))


class LockTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.path = os.path.join(d, "ally-bg.lock")

    def test_no_lock_file_is_nobody_to_share_with(self):
        hold = card.try_lock(self.path)
        self.assertIsNotNone(hold)
        hold.release()
        self.assertFalse(os.path.exists(self.path))                 # and none is made

    def test_one_holder_at_a_time_and_released_means_free(self):
        open(self.path, "w").close()
        first = card.try_lock(self.path)
        self.assertIsNone(card.try_lock(self.path))
        first.release()
        first.release()                                             # twice is harmless
        with card.try_lock(self.path):
            self.assertIsNone(card.try_lock(self.path))
        self.assertIsNotNone(card.try_lock(self.path))


class _Clock(list):
    """A test's clock that does something once it is past `at`."""

    def __init__(self, at, then):
        super(_Clock, self).__init__([0.0])
        self.at, self.then = at, then

    def __setitem__(self, i, t):
        super(_Clock, self).__setitem__(i, t)
        if t >= self.at:
            self.then()


class TakeTests(unittest.TestCase):
    """How the card is waited for. The clock is the test's own: each sleep moves it on."""

    def setUp(self):
        self.t, self.said, self.locks = [0.0], [], []
        self.addCleanup(procs.unfreeze)

    def take(self, need=9000, session=(), lock=(), free=(), setting=True, **kw):
        """Each of session, lock and free is read off its list, the last value for ever."""
        def reader(values, default):
            left = list(values) or [default]
            return lambda: left.pop(0) if len(left) > 1 else left[0]
        test, get_lock = self, reader(lock, True)

        class _Hold(card.Hold):
            def release(self):
                test.locks.append("let go")

        def locker():
            return _Hold() if get_lock() else None

        def sleep(s):
            self.t[0] += s
        return card.take(need, say=self.said.append, sleep=sleep, now=lambda: self.t[0],
                         in_session=reader(session, False), lock=locker,
                         free=reader(free, None), setting=lambda: setting, **kw)

    def test_a_free_card_is_taken_at_once_and_nothing_is_said(self):
        hold, why = self.take(free=[15138])
        self.assertIsNotNone(hold)
        self.assertEqual((why, self.said, self.t[0]), ("", [], 0.0))

    def test_a_machine_that_cannot_say_what_is_free_is_not_waited_for(self):
        hold, _why = self.take(free=[None])                         # every Mac
        self.assertIsNotNone(hold)
        self.assertEqual(self.t[0], 0.0)

    def test_a_session_is_waited_out_however_long_it_is(self):
        """His rule has no limit: "until the ai session is done"."""
        hold, _why = self.take(session=[True] * 5000 + [False], free=[15138], patience=60)
        self.assertIsNotNone(hold)
        self.assertGreater(self.t[0], 9000)
        self.assertEqual(self.said, [card.SESSION, ""])             # said once, then taken back

    def test_a_paused_pipeline_is_a_session(self):
        procs.freeze()
        seen = []

        def sleep_then_thaw(_s):
            seen.append(1)
            procs.unfreeze()
        hold, _why = card.take(9000, sleep=sleep_then_thaw, now=lambda: 0.0,
                               in_session=lambda: False, lock=card.Hold, free=lambda: None,
                               setting=lambda: True)
        self.assertIsNotNone(hold)
        self.assertEqual(seen, [1])

    def test_with_the_pause_switched_off_a_session_is_not_waited_for(self):
        hold, _why = self.take(session=[True], lock=[False], free=[15138], setting=False)
        self.assertIsNotNone(hold)
        self.assertEqual(self.t[0], 0.0)

    def test_another_program_is_waited_for_and_then_gone_on_without(self):
        hold, _why = self.take(lock=[False, False, True], free=[15138])
        self.assertIsNotNone(hold)
        self.assertEqual(self.said, [card.BUSY, ""])
        self.said, self.t = [], [0.0]
        hold, why = self.take(lock=[False], patience=60)
        self.assertEqual((hold, why), (None, card.BUSY))
        self.assertLess(self.t[0], 70)

    def test_the_lock_is_let_go_while_waiting_for_room(self):
        """An AI start waits half a minute for the lock and then gives up. Sitting on it with
        nothing loaded, waiting for memory, would be what stopped it."""
        hold, _why = self.take(free=[2500, 2500, 15138])
        self.assertIsNotNone(hold)
        self.assertEqual(self.locks, ["let go", "let go"])
        self.assertEqual(self.said[0], "the graphics card is full (2.4 GB free, 8.8 needed)")

    def mark(self, free=(15138,), before=None, during=None, **kw):
        """What stood in the mark at each look at the card, and what stands there afterwards."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path, seen, session = os.path.join(d, "ally-bg.wanted"), [], list(kw.pop("session"))

        def read():
            try:
                with open(path) as f:
                    return f.read(), round(self.t[0] - os.stat(path).st_mtime)
            except OSError:
                return None
        if before:
            with open(path, "w") as f:
                f.write(before)

        def in_session():
            seen.append(read())
            if during and len(session) == 1:
                with open(path, "w") as f:
                    f.write(during)
            return session.pop(0) if len(session) > 1 else session[0]
        real = os.replace

        def replace(a, b):                          # a file made now is as old as the test's clock
            os.utime(a, (self.t[0], self.t[0]))
            real(a, b)
        with mock.patch.object(card.os, "replace", replace):
            answer = card.take(9000, say=self.said.append, now=lambda: self.t[0], lock=card.Hold,
                               sleep=lambda s: self.t.__setitem__(0, self.t[0] + s),
                               in_session=in_session, free=lambda: free[0], setting=lambda: True,
                               wanted=path, **kw)
        self.assertEqual([x for x in os.listdir(d) if x != "ally-bg.wanted"], [])
        return answer, seen, read()

    def test_a_wait_says_who_waits_and_goes_on_saying_it(self):
        """Asked for by the local AI's chat, 2026-12-28: it keeps the card for ten minutes after its
        last answer, and for one where this mark names somebody. Over 180 s old it says nothing."""
        (hold, _why), seen, after = self.mark(session=[True] * 200 + [False])
        self.assertIsNotNone(hold)
        self.assertIsNone(seen[0])
        self.assertEqual({x[0] for x in seen[1:]}, {"Expurgate\n"})
        self.assertLessEqual(max(x[1] for x in seen[1:]), 60)
        self.assertIsNone(after, "the card is ours: nobody waits")

    def test_the_mark_goes_when_the_wait_is_given_up(self):
        abort = threading.Event()
        self.t = _Clock(100.0, abort.set)
        (hold, why), seen, after = self.mark(session=[True], abort=abort)
        self.assertEqual((hold, why), (None, cancel.REASON))
        self.assertEqual(seen[-1][0], "Expurgate\n")
        self.assertIsNone(after)

    def test_nobody_else_s_mark_is_taken_away(self):
        for kw in ({"session": [False], "before": "Visionary\n"},
                   {"session": [True, True, False], "during": "Visionary\n"}):
            _answer, _seen, after = self.mark(**kw)
            self.assertEqual(after[0], "Visionary\n")

    def test_a_machine_with_no_such_lock_is_told_nothing(self):
        missing = os.path.join(tempfile.gettempdir(), "no-such-folder", "ally-bg")
        with mock.patch.multiple(card, LOCK_PATH=missing + ".lock", WANTED_PATH=missing + ".wanted"):
            hold, _why = card.take(9000, say=self.said.append, now=lambda: self.t[0],
                                   sleep=lambda s: self.t.__setitem__(0, self.t[0] + s),
                                   in_session=iter([True, False]).__next__, free=lambda: None,
                                   setting=lambda: True)
        self.assertIsNotNone(hold)

    def test_a_cancel_ends_the_wait(self):
        abort = threading.Event()
        abort.set()
        self.assertEqual(self.take(session=[True], abort=abort), (None, cancel.REASON))


if __name__ == "__main__":
    unittest.main()
