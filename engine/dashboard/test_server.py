"""Tests for the engine's HTTP surface. Pure logic only — no sockets."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import segmap  # noqa: E402
import server
import worklist  # noqa: E402


class _Maps(unittest.TestCase):
    """Every durable file must be redirected in tests. Visionary polluted its live state dir five
    separate times, and a test that writes into ~/.discretion would corrupt a real review."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self._real = server.MAPS_DIR
        server.MAPS_DIR = self.d
        self.sm = segmap.new_map("fp1", "A Film.mkv", 100.0, "24000/1001", 3840, 2160)
        self.sm["moments"] = [
            segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0,
                              severity=4, bucket="review"),
            segmap.new_moment("m1", "language", "deity", 200, 210, 1,
                              severity=2, bucket="review"),
            segmap.new_moment("m2", "language", "deity", 300, 310, 1,
                              severity=2, bucket="review"),
            segmap.new_moment("m3", "nudity", "FEET_EXPOSED", 400, 500, 2,
                              severity=1, bucket="low_confidence"),
        ]
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))

    def tearDown(self):
        server.MAPS_DIR = self._real
        server._SELECTED["fingerprint"] = None
        shutil.rmtree(self.d, ignore_errors=True)


class TestState(_Maps):
    def test_lists_the_queue_with_bucket_counts(self):
        st = server.build_state()
        self.assertEqual(len(st["queue"]), 1)
        self.assertEqual(st["queue"][0]["counts"]["review"]["total"], 3)

    def test_selects_the_first_film_when_none_chosen(self):
        st = server.build_state()
        self.assertEqual(st["selected"], "fp1")
        self.assertEqual(len(st["moments"]), 4)

    def test_max_queue_comes_from_the_pins(self):
        self.assertEqual(server.build_state()["max_queue"], 5)

    def test_an_unreadable_map_is_skipped_not_fatal(self):
        """One corrupt file must not take the whole queue down."""
        with open(os.path.join(self.d, "bad.json"), "w") as f:
            f.write("{truncated")
        self.assertEqual(len(server.build_state()["queue"]), 1)


class TestDecision(_Maps):
    def test_single_moment(self):
        ok, why, n = server.apply_decision("fp1", "black_box", moment_id="m0")
        self.assertTrue(ok)
        self.assertEqual(n, 1)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][0]["decision"], "black_box")
        self.assertEqual(sm["moments"][0]["decision_source"], "me")

    def test_bulk_by_label_hits_every_match(self):
        """The action that makes a long queue tractable — one keypress for every instance of a
        word in the film."""
        ok, _why, n = server.apply_decision("fp1", "mute", label="deity", scope="label")
        self.assertTrue(ok)
        self.assertEqual(n, 2)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][1]["decision_source"], "bulk_rule")

    def test_bulk_does_not_touch_other_labels(self):
        server.apply_decision("fp1", "mute", label="deity", scope="label")
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][0]["decision"], "pending")

    def test_an_unknown_decision_is_refused(self):
        """A typo'd action must not be written into the map as if it were real."""
        ok, why, _n = server.apply_decision("fp1", "obliterate", moment_id="m0")
        self.assertFalse(ok)
        self.assertIn("unknown decision", why)

    def test_an_unknown_film_is_refused(self):
        self.assertFalse(server.apply_decision("nope", "mute", moment_id="m0")[0])

    def test_a_miss_reports_zero_rather_than_success(self):
        ok, _why, n = server.apply_decision("fp1", "mute", moment_id="nosuch")
        self.assertFalse(ok)
        self.assertEqual(n, 0)


class TestSubmitGate(_Maps):
    def test_refused_while_gating_moments_are_undecided(self):
        ready, reason = segmap.ready_for_pass2(self.sm)
        self.assertFalse(ready)
        self.assertIn("undecided", reason)

    def test_low_confidence_does_not_block(self):
        """m3 is low_confidence and stays pending; the other three decide the gate."""
        for mid, dec in (("m0", "black_box"), ("m1", "mute"), ("m2", "mute")):
            server.apply_decision("fp1", dec, moment_id=mid)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertTrue(segmap.ready_for_pass2(sm)[0])



class QueueEndpointTests(unittest.TestCase):
    """The queue card's surface. All of it is local-file work, because /api/state is polled every
    1.5 s and a cold NAS cache on that path would hang every poll for the length of an outage."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.olds = server.STATE_DIR, server.MAPS_DIR
        server.STATE_DIR = self.tmp
        server.MAPS_DIR = os.path.join(self.tmp, "maps")
        os.makedirs(server.MAPS_DIR, exist_ok=True)
        server._SUP["supervisor"] = None
        server._SUP["events"] = []

    def tearDown(self):
        server.STATE_DIR, server.MAPS_DIR = self.olds
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_view_is_empty_before_anything_is_queued(self):
        v = server._worklist_view()
        self.assertEqual(v["items"], [])
        self.assertEqual(v["max"], worklist.MAX_QUEUE)
        self.assertFalse(v["running"])

    def test_a_queued_film_with_no_map_shows_as_unscanned(self):
        wl = worklist.new_list()
        worklist.add(wl, "/Media/Movies/Arrival (2016).mkv", "PG-13")
        worklist.save(wl, worklist.list_path(self.tmp))
        v = server._worklist_view()
        self.assertEqual(v["items"][0]["state"], "unscanned")
        self.assertEqual(v["items"][0]["tier"], "PG-13")
        self.assertEqual(v["items"][0]["name"], "Arrival (2016).mkv")

    def test_the_event_ring_is_bounded(self):
        """An unbounded log on a long overnight batch is a memory leak in a process that has to
        survive until morning."""
        for i in range(server.MAX_EVENTS + 50):
            server._record_event("tick", {"i": i})
        self.assertEqual(len(server._SUP["events"]), server.MAX_EVENTS)
        self.assertEqual(server._SUP["events"][-1]["detail"]["i"], server.MAX_EVENTS + 49)

    def test_the_supervisor_is_not_created_at_import(self):
        """Importing this module must not begin downloading a 33 GB film."""
        self.assertIsNone(server._SUP["supervisor"])

    def test_the_supervisor_is_created_lazily_and_only_once(self):
        a = server.supervisor()
        b = server.supervisor()
        self.assertIs(a, b)


if __name__ == "__main__":
    unittest.main()
