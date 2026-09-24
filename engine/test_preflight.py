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


class PolicySubstanceTests(unittest.TestCase):
    """Preflight asking about SUBSTANCE, not wiring.

    On 2026-09-24 the lexicon's slur category was declared in CATEGORIES, mapped to severity 1 at
    every tier — the strictest rule in the profile table — and contained no entries. Nothing failed,
    because nothing was wrong with the wiring. A preflight that only asks whether files and binaries
    exist cannot see that."""

    def _with_lexicon(self, entries):
        import json
        import os
        import shutil
        import tempfile
        import preflight as pf
        d = tempfile.mkdtemp()
        p = os.path.join(d, "lexicon.json")
        with open(p, "w") as fh:
            json.dump({"entries": [list(e) for e in entries]}, fh)
        real = os.path.expanduser
        pf.os.path.expanduser = lambda x: p if x.endswith("lexicon.json") else real(x)
        try:
            return {c["id"]: c for c in pf.check_policy()}
        finally:
            pf.os.path.expanduser = real
            shutil.rmtree(d, ignore_errors=True)

    def test_an_empty_slur_category_FAILS_the_preflight(self):
        import lexicon
        rows = self._with_lexicon([e for e in lexicon.DEFAULT_ENTRIES if e[1] != "slur"])
        self.assertFalse(rows["lexicon:slur"]["ok"])
        self.assertEqual(rows["lexicon:slur"]["severity"], "fail")

    def test_a_populated_lexicon_passes(self):
        import lexicon
        rows = self._with_lexicon(lexicon.DEFAULT_ENTRIES)
        for cat in ("slur", "profanity", "deity", "sexual", "crude"):
            self.assertTrue(rows["lexicon:" + cat]["ok"], cat)

    def test_the_count_comes_from_the_INDEX_not_from_the_defaults(self):
        """The first version of this check fell back to DEFAULT_ENTRIES when an attribute was
        missing, so it reported 24 entries for a lexicon containing none — a check that could not
        fail, which is the exact failure it was written to catch."""
        import lexicon
        rows = self._with_lexicon([e for e in lexicon.DEFAULT_ENTRIES if e[1] != "slur"])
        self.assertEqual(rows["lexicon:slur"]["detail"], "0 entries")

    def test_categories_counts_base_words_not_surface_forms(self):
        """"fuck" carries eleven variants; counting those would make one entry look like a
        populated category."""
        import lexicon
        lx = lexicon.Lexicon([("fuck", "profanity", 4, ["fucks", "fucked", "fucking", "fuckin"])])
        self.assertEqual(lx.categories(), {"profanity": 1})

    def test_a_category_that_failed_to_load_reports_empty_rather_than_optimistic(self):
        """Counted off the built index, which is what `match` actually consults."""
        import lexicon
        lx = lexicon.Lexicon([("x", "not_a_category", 3, [])])
        self.assertEqual(lx.categories(), {})


class LexiconSourceTests(unittest.TestCase):
    def test_an_unreadable_lexicon_warns_instead_of_passing_silently(self):
        """lexicon.load falls back to the built-in defaults when a file exists and cannot be
        parsed, so Adam's own edits are ignored while the app reports a filtered film — the same
        silent-fallback shape as an unreadable calibration."""
        import os
        import shutil
        import tempfile
        import preflight as pf
        d = tempfile.mkdtemp()
        p = os.path.join(d, "lexicon.json")
        with open(p, "w") as fh:
            fh.write("{ not json")
        real = os.path.expanduser
        pf.os.path.expanduser = lambda x: p if x.endswith("lexicon.json") else real(x)
        try:
            rows = {c["id"]: c for c in pf.check_policy()}
        finally:
            pf.os.path.expanduser = real
            shutil.rmtree(d, ignore_errors=True)
        self.assertFalse(rows["lexicon:source"]["ok"])
        self.assertTrue(rows["lexicon:source"]["fix"])

    def test_the_built_in_defaults_are_not_reported_as_a_problem(self):
        """Running without a lexicon file is the normal case, not a fault."""
        import preflight as pf
        rows = {c["id"]: c for c in pf.check_policy()}
        self.assertTrue(rows["lexicon:source"]["ok"])
