"""Expurgate on a Mac WITHOUT Visionary (user-dictated 2026-10-07: "this app needs to completely
function even if visionary isn't on this computer"). Each test removes one thing Visionary would have
provided and checks Expurgate still does its whole job."""

import json
import os
import shutil
import tempfile
import unittest

import cast
import runners
import segmap
import visionary
import worklist


class PlexWithoutVisionaryTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.own = os.path.join(self.d, "expurgate.json")
        self.vis = os.path.join(self.d, "no-visionary", "config.json")   # never created

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _own(self, doc):
        with open(self.own, "w") as f:
            json.dump(doc, f)

    def test_expurgates_own_config_is_enough(self):
        self._own({"plex_url": "http://nas:32400", "plex_token": "t"})
        self.assertEqual(cast._config(own=self.own, visionary=self.vis, environ={}),
                         ("http://nas:32400", "t"))
        self.assertEqual(cast.config_source(own=self.own, visionary=self.vis, environ={}), "expurgate")

    def test_own_config_wins_over_visionarys(self):
        os.makedirs(os.path.dirname(self.vis))
        with open(self.vis, "w") as f:
            json.dump({"plex_url": "http://old", "plex_token": "old"}, f)
        self._own({"plex_url": "http://new", "plex_token": "new"})
        self.assertEqual(cast._config(own=self.own, visionary=self.vis, environ={})[0], "http://new")

    def test_a_url_and_token_never_come_from_different_places(self):
        self._own({"plex_url": "http://nas:32400"})                      # token missing here
        os.makedirs(os.path.dirname(self.vis))
        with open(self.vis, "w") as f:
            json.dump({"plex_token": "elsewhere"}, f)
        self.assertEqual(cast._config(own=self.own, visionary=self.vis, environ={}), (None, None))

    def test_with_no_plex_at_all_the_scan_carries_on_with_generic_captions(self):
        real = cast._config
        cast._config = lambda *a, **k: (None, None)
        try:
            rows, why = cast.fetch_cast("Drive (2011)")
        finally:
            cast._config = real
        self.assertEqual(rows, [])
        self.assertIn("no Plex", why)


class PresenceTests(unittest.TestCase):
    def test_absent_means_not_installed_and_not_listening(self):
        p = visionary.presence(paths=("/nonexistent/Visionary.app",), probe=lambda: False)
        self.assertEqual(p, {"installed": False, "running": False, "present": False})

    def test_a_closed_port_answers_fast_and_false(self):
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()                                                       # nothing listens there now
        self.assertFalse(visionary.listening(port=port))


class PipelineWithoutVisionaryTests(unittest.TestCase):
    """A whole pass with the REAL default lease path and nothing on Visionary's port."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "maps"))
        import settings
        self._real = (settings.STATE_DIR, visionary._post)
        settings.STATE_DIR = self.tmp
        visionary._post = lambda path, body, base=None: (False, "URLError: [Errno 61] Connection refused")

    def tearDown(self):
        import settings
        settings.STATE_DIR, visionary._post = self._real
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_scan_completes_and_nothing_claims_visionary_is_paused(self):
        maps = os.path.join(self.tmp, "maps")

        def scan(local, tier, abort=None):
            sm = segmap.new_map("fp", "a.mkv", 100.0, "24000/1001", 3840, 2160)
            sm["state"] = "awaiting_review"
            segmap.save(sm, segmap.map_path(maps, "fp"), "t")
            return sm, {"ok": True}

        wl = worklist.new_list()
        worklist.add(wl, "/Media/a.mkv", "PG")
        worklist.save(wl, worklist.list_path(self.tmp), "t")
        sup = runners.Supervisor(state_dir=self.tmp, scratch=os.path.join(self.tmp, "scratch"),
                                 download=None, scan=scan, render=None,
                                 now=lambda: "t", sleep=lambda s: None, lease_renew_seconds=0)
        kind, detail = sup.tick()
        self.assertEqual(kind, "pass1", detail)
        self.assertFalse(sup.lease_state["held"], "no Visionary, so nothing may say it is paused")


if __name__ == "__main__":
    unittest.main()
