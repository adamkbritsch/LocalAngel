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


class WaitTests(unittest.TestCase):
    def test_waits_while_streaming_then_proceeds(self):
        answers = iter([(True, "someone is streaming"), (True, "someone is streaming"), (False, "no stream")])
        waits = []
        ok = sg.wait_for_no_stream(check=lambda: next(answers), sleep=lambda s: None,
                                   on_wait=lambda why, w: waits.append(w), poll=120)
        self.assertTrue(ok)
        self.assertEqual(waits, [0, 120])

    def test_a_removed_film_stops_waiting(self):
        abort = threading.Event()
        abort.set()
        self.assertFalse(sg.wait_for_no_stream(abort=abort, check=lambda: (True, "x"),
                                               sleep=lambda s: None))


if __name__ == "__main__":
    unittest.main()
