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
from test_runners import nobody_on_the_machine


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
        nobody_on_the_machine(self)
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "maps"))
        import settings
        self._real = (settings.STATE_DIR, visionary._post, visionary.running)
        settings.STATE_DIR = self.tmp
        self.posts = []
        visionary._post = lambda path, body, base=None: (self.posts.append(path) or
                                                          (False, "URLError: [Errno 61] Connection refused"))
        visionary.running = lambda *a, **k: False          # no Visionary on this Mac

    def tearDown(self):
        import settings
        settings.STATE_DIR, visionary._post, visionary.running = self._real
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
        worklist.switch(wl, "/Media/a.mkv", True)
        worklist.save(wl, worklist.list_path(self.tmp), "t")
        sup = runners.Supervisor(state_dir=self.tmp, scratch=os.path.join(self.tmp, "scratch"),
                                 download=None, scan=scan, render=None,
                                 now=lambda: "t", sleep=lambda s: None, lease_renew_seconds=0)
        kind, detail = sup.tick()
        self.assertEqual(kind, "pass1", detail)
        self.assertFalse(sup.lease_state["held"], "no Visionary, so nothing may say it is paused")
        self.assertEqual(self.posts, [], "nothing is asked of a Visionary that is not running")


class IdentityTests(unittest.TestCase):
    """Review 2026-10-07: AnkiConnect's default port is also 8765."""

    def test_only_visionarys_own_engine_counts(self):
        self.assertTrue(visionary.is_visionary_command(
            "/usr/bin/python3 /Users/x/topaz-overnight-pipeline/Visionary.app/Contents/Resources/engine/dashboard/server.py"))
        self.assertFalse(visionary.is_visionary_command("/Applications/Anki.app/Contents/MacOS/anki"))
        self.assertFalse(visionary.is_visionary_command(""))

    def test_a_stranger_on_the_port_is_not_visionary(self):
        self.assertFalse(visionary.running(connect=lambda: True,
                                           command=lambda port: "/Applications/Anki.app/Contents/MacOS/anki"))
        self.assertFalse(visionary.running(connect=lambda: False, command=lambda port: self.fail("asked")))

    def test_an_odd_reply_never_raises(self):
        """A lease exception reaches tick() and fails the FILM."""
        real = visionary._post
        visionary._post = lambda path, body, base=None: (True, None)
        try:
            self.assertTrue(visionary.take("x")[0])
            self.assertTrue(visionary.release("x")[0])
        finally:
            visionary._post = real


class LeaseLogTests(unittest.TestCase):
    def test_a_repeated_lease_answer_is_logged_once(self):
        events = []
        sup = runners.Supervisor(state_dir=tempfile.mkdtemp(), scratch=tempfile.mkdtemp(),
                                 take_lease=lambda w: (True, "x"), release_lease=lambda w: (True, "y"),
                                 on_event=lambda k, d: events.append(k))
        for _ in range(3):
            sup._lease_event("lease_renewed", True, runners.NO_VISIONARY, "Pass 1")
            sup._note_lease(True, runners.NO_VISIONARY, "Pass 1")
        self.assertEqual(events, ["lease_renewed"])


class NasSettingsTests(unittest.TestCase):
    """A fresh Mac has nothing but Expurgate's own config to say where the NAS is."""

    def test_missing_keys_are_named_never_their_values(self):
        import transfer
        d = tempfile.mkdtemp()
        real = transfer.CONFIG_FILE
        transfer.CONFIG_FILE = os.path.join(d, "config.json")
        saved = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("EXPURGATE_NAS_FTP_")}
        try:
            self.assertEqual(transfer.config_problems(), ["ftp_hosts", "ftp_user", "ftp_pass"])
            with open(transfer.CONFIG_FILE, "w") as f:
                json.dump({"ftp_hosts": ["h"], "ftp_user": "u", "ftp_pass": "secret"}, f)
            self.assertEqual(transfer.config_problems(), [])
        finally:
            transfer.CONFIG_FILE = real
            os.environ.update(saved)
            shutil.rmtree(d, ignore_errors=True)

    def test_the_example_config_names_every_key_the_engine_reads(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "config.example.json")) as f:
            keys = set(json.load(f))
        self.assertEqual(keys, {"ftp_hosts", "ftp_port", "ftp_user", "ftp_pass", "plex_url", "plex_token"})


if __name__ == "__main__":
    unittest.main()
