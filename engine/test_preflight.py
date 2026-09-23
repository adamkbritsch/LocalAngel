"""Tests for preflight.py's pure parts and its exit-code contract."""
import unittest

import preflight


def c(cid, ok, sev="fail"):
    return {"id": cid, "ok": ok, "severity": sev, "detail": "", "fix": ""}


class TestSummarize(unittest.TestCase):
    def test_all_pass(self):
        self.assertEqual(preflight.summarize([c("a", True), c("b", True)]), (True, 0, 0))

    def test_a_hard_failure_clears_hard_ok(self):
        self.assertEqual(preflight.summarize([c("a", True), c("b", False)]), (False, 1, 0))

    def test_a_warning_does_not_clear_hard_ok(self):
        """Visionary not running is a warning, not a gate — there is simply nothing to yield to."""
        self.assertEqual(preflight.summarize([c("a", True), c("b", False, "warn")]), (True, 0, 1))

    def test_counts_both_kinds(self):
        got = preflight.summarize([c("a", False), c("b", False, "warn"), c("c", False)])
        self.assertEqual(got, (False, 2, 1))

    def test_empty_is_passing(self):
        self.assertEqual(preflight.summarize([]), (True, 0, 0))


class TestCheckShape(unittest.TestCase):
    def test_every_check_carries_the_full_contract(self):
        """The in-app Setup section and the CLI both read these keys; a missing one shows a blank
        row with no fix string, which is worse than a failure."""
        for chk in preflight.run_all():
            for key in ("id", "ok", "severity", "detail", "fix"):
                self.assertIn(key, chk, chk.get("id"))
            self.assertIn(chk["severity"], ("fail", "warn"), chk["id"])
            self.assertIsInstance(chk["ok"], bool)

    def test_ids_are_unique(self):
        ids = [chk["id"] for chk in preflight.run_all()]
        self.assertEqual(len(ids), len(set(ids)), "duplicate check ids collapse rows in the UI")

    def test_every_failable_check_offers_a_fix(self):
        """A failing check with no fix string is a dead end for the user and for an agent."""
        for chk in preflight.run_all():
            if chk["severity"] == "fail":
                self.assertTrue(chk["fix"], "%s has no fix string" % chk["id"])


class TestExitCodes(unittest.TestCase):
    def test_contract(self):
        """0 all pass, 1 hard failure, 2 warnings only — same as Visionary's, so the same scripts
        and the same agent loop work against both. Output is captured: a test that prints its
        subject's stdout into the suite's makes a green run unreadable."""
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = preflight.main(["--json"])
        self.assertEqual(rc, 0)
        self.assertIn("hard_ok", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
