"""The Visionary handshake, exercised against a real HTTP server rather than a mocked urllib —
because every interesting case here is a wire-level one: a 404 from an older build, a refusal, a
connection to nothing at all."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import visionary


class Fake(object):
    """A stand-in Visionary on a real socket."""

    def __init__(self, state=None, yield_response=None, yield_status=200):
        self.state = state if state is not None else {"automation_enabled": True,
                                                      "status": "armed",
                                                      "yield_lease": {"held": False}}
        self.yield_response = yield_response or {"ok": True, "detail": "held for 900 second(s)",
                                                 "effective_now": True}
        self.yield_status = yield_status
        self.posts = []
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a):
                pass

            def _send(self, doc, status=200):
                body = json.dumps(doc).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/state":
                    return self._send(outer.state)
                self._send({"error": "no"}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                if self.path == "/api/yield":
                    outer.posts.append(body)
                    return self._send(outer.yield_response, outer.yield_status)
                self._send({"error": "no"}, 404)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class PresenceTests(unittest.TestCase):
    def test_a_running_visionary_is_detected_with_its_capabilities(self):
        f = Fake()
        try:
            ok, d = visionary.present(f.base)
            self.assertTrue(ok)
            self.assertTrue(d["armed"])
            self.assertTrue(d["supports_yield"])
        finally:
            f.close()

    def test_an_older_build_reports_as_present_but_without_yield(self):
        """A Visionary that predates the endpoint answers /api/state without a yield_lease field."""
        f = Fake(state={"automation_enabled": True, "status": "armed"})
        try:
            ok, d = visionary.present(f.base)
            self.assertTrue(ok)
            self.assertFalse(d["supports_yield"])
        finally:
            f.close()

    def test_nothing_listening_is_not_present_and_does_not_raise(self):
        ok, detail = visionary.present("http://127.0.0.1:1")
        self.assertFalse(ok)
        self.assertIsInstance(detail, str)


class TakeTests(unittest.TestCase):
    def test_a_granted_lease_reports_how_long(self):
        f = Fake()
        try:
            ok, detail = visionary.take("Pass 1 on Arrival", 900, f.base)
            self.assertTrue(ok)
            self.assertIn("900", detail)
            self.assertEqual(f.posts[0]["holder"], "discretion")
            self.assertEqual(f.posts[0]["reason"], "Pass 1 on Arrival")
        finally:
            f.close()

    def test_a_lease_granted_during_a_protected_stage_says_it_is_not_in_force(self):
        """Granted but not yet effective, because a lease never cuts into resolve, extend or upload.
        A caller that did not know this would blame the lease for a slow scan."""
        f = Fake(yield_response={"ok": True, "detail": "held", "effective_now": False,
                                 "current_stage": "resolve"})
        try:
            ok, detail = visionary.take("Pass 2", 900, f.base)
            self.assertTrue(ok)
            self.assertIn("not in force yet", detail)
            self.assertIn("resolve", detail)
        finally:
            f.close()

    def test_a_refusal_is_benign(self):
        """Usually another holder. Still not a reason to stop filtering a film."""
        f = Fake(yield_response={"ok": False, "detail": "someone else holds the machine"})
        try:
            ok, detail = visionary.take("Pass 1", 900, f.base)
            self.assertTrue(ok, "a refused lease must not stop the work")
            self.assertIn("carrying on", detail)
        finally:
            f.close()

    def test_a_404_from_an_older_build_is_benign(self):
        f = Fake(yield_status=404, yield_response={"error": "unknown"})
        try:
            ok, detail = visionary.take("Pass 1", 900, f.base)
            self.assertTrue(ok)
            self.assertIn("404", detail)
            self.assertIn("carrying on", detail)
        finally:
            f.close()

    def test_an_absent_visionary_is_benign(self):
        """The whole posture: the only thing worse than not getting the lease is not running."""
        ok, detail = visionary.take("Pass 1", 900, "http://127.0.0.1:1")
        self.assertTrue(ok)
        self.assertIn("carrying on", detail)


class ReleaseTests(unittest.TestCase):
    def test_release_sends_the_release_flag_and_the_holder(self):
        f = Fake(yield_response={"ok": True, "detail": "released discretion"})
        try:
            ok, detail = visionary.release("Pass 1 finished", f.base)
            self.assertTrue(ok)
            self.assertTrue(f.posts[0]["release"])
            self.assertEqual(f.posts[0]["holder"], "discretion")
            self.assertIn("released", detail)
        finally:
            f.close()

    def test_a_failed_release_is_benign_because_the_ttl_does_it_anyway(self):
        """A cleanup path that must run is a cleanup path that sometimes does not."""
        ok, detail = visionary.release("done", "http://127.0.0.1:1")
        self.assertTrue(ok)
        self.assertIn("lapse on its own", detail)


class PairTests(unittest.TestCase):
    def test_the_disabled_pair_is_a_pair_of_no_ops(self):
        take, release = visionary.lease_pair(enabled=False)
        self.assertEqual(take("why"), (True, "yielding disabled"))
        self.assertEqual(release("why"), (True, "yielding disabled"))

    def test_the_enabled_pair_actually_posts(self):
        f = Fake()
        try:
            take, release = visionary.lease_pair(base=f.base)
            take("Pass 1")
            release("done")
            self.assertEqual(len(f.posts), 2)
        finally:
            f.close()

    def test_the_holder_is_a_constant_so_a_lease_can_be_attributed(self):
        self.assertEqual(visionary.HOLDER, "discretion")


if __name__ == "__main__":
    unittest.main()
