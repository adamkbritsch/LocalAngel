"""Tests for lexicon.py. The variant tests encode the live-caught orthography failure."""
import unittest

import lexicon


class TestNormalize(unittest.TestCase):
    def test_strips_case_and_trailing_punctuation(self):
        self.assertEqual(lexicon.normalize("Christ."), "christ")
        self.assertEqual(lexicon.normalize("Dammit,"), "dammit")

    def test_folds_smart_apostrophes_but_keeps_internal_ones(self):
        """The ASR emits a typographic apostrophe; "fuckin'" must still reach its entry."""
        self.assertEqual(lexicon.normalize("fuckin’"), "fuckin")
        self.assertEqual(lexicon.normalize("don’t"), "don't")

    def test_drops_possessive(self):
        self.assertEqual(lexicon.normalize("God's"), "god")

    def test_empty_is_empty(self):
        for v in ("", None, "   ", "!!!"):
            self.assertEqual(lexicon.normalize(v), "")


class TestVariantMatching(unittest.TestCase):
    def setUp(self):
        self.lx = lexicon.Lexicon()

    def test_the_live_caught_dammit(self):
        """MEASURED 2026-09-22: whisper wrote "Damn it" as the single token "Dammit", and "damn"
        (d-a-m-n) is NOT a substring of "dammit" (d-a-m-m-i-t). A word the lexicon cannot match is
        a word the filter never mutes, silently. This is the reason variants exist at all."""
        self.assertIsNotNone(self.lx.match("Dammit"))
        self.assertIsNotNone(self.lx.match("dammit,"))

    def test_dropped_g_casual_forms(self):
        self.assertIsNotNone(self.lx.match("fuckin'"))
        self.assertIsNotNone(self.lx.match("fuckin"))

    def test_compounds_reach_their_base_entry(self):
        for w in ("motherfucker", "bullshit", "asshole", "sonofabitch", "dipshit"):
            self.assertIsNotNone(self.lx.match(w), "%s should match" % w)

    def test_a_form_claimed_twice_keeps_the_more_severe_entry(self):
        """"goddammit" must not be downgraded to plain "damn" severity 1."""
        cat, sev, base = self.lx.match("goddammit")
        self.assertEqual(cat, "deity")
        self.assertEqual(base, "goddamn")
        self.assertGreater(sev, self.lx.match("dammit")[1])

    def test_ordinary_words_do_not_match(self):
        for w in ("hello", "assess", "class", "grass", "Don't", "passage"):
            self.assertIsNone(self.lx.match(w), "%s must NOT be flagged" % w)

    def test_allow_list_overrides_a_match(self):
        lx = lexicon.Lexicon(allow=["hell"])
        self.assertIsNone(lx.match("hell"))
        self.assertIsNotNone(lx.match("damn"))


class TestTiers(unittest.TestCase):
    def test_all_three_tiers_exist_and_cover_every_category(self):
        for name in ("G", "PG", "PG-13"):
            self.assertIn(name, lexicon.TIERS)
            for cat in lexicon.CATEGORIES:
                self.assertIn(cat, lexicon.TIERS[name])

    def test_tiers_are_monotonically_more_permissive(self):
        """G must never allow something PG mutes, and PG never something PG-13 mutes."""
        for cat in lexicon.CATEGORIES:
            g, pg, pg13 = (lexicon.TIERS[t][cat] for t in ("G", "PG", "PG-13"))
            self.assertLessEqual(g, pg, "%s: G should be at least as strict as PG" % cat)
            self.assertLessEqual(pg, pg13, "%s: PG should be at least as strict as PG-13" % cat)

    def test_slurs_are_muted_at_every_tier(self):
        for t in ("G", "PG", "PG-13"):
            self.assertEqual(lexicon.TIERS[t]["slur"], 1)

    def test_deity_exclamation_survives_pg13_but_not_pg(self):
        """MEASURED tier behaviour: 'god' is deity severity 1."""
        lx = lexicon.Lexicon()
        _cat, sev, _b = lx.match("god")
        self.assertLess(sev, lexicon.TIERS["PG-13"]["deity"])
        self.assertGreaterEqual(sev, lexicon.TIERS["PG"]["deity"])


class TestFlagged(unittest.TestCase):
    def setUp(self):
        self.lx = lexicon.Lexicon()
        self.words = [{"text": t, "start_cs": i * 50.0, "end_cs": i * 50.0 + 20.0}
                      for i, t in enumerate(["Oh", "my", "god,", "what", "the", "fuck"])]

    def test_pg13_mutes_only_the_strong_word(self):
        got = self.lx.flagged(self.words, "PG-13")
        self.assertEqual([w["text"] for _i, w, _c, _s in got], ["fuck"])

    def test_g_mutes_both(self):
        got = self.lx.flagged(self.words, "G")
        self.assertEqual(sorted(w["text"] for _i, w, _c, _s in got), ["fuck", "god,"])

    def test_unknown_tier_falls_back_to_pg_rather_than_muting_nothing(self):
        """A typo'd tier name must not silently disable the filter."""
        self.assertTrue(self.lx.flagged(self.words, "nonsense"))

    def test_empty_input_is_empty(self):
        self.assertEqual(self.lx.flagged([], "PG"), [])
        self.assertEqual(self.lx.flagged(None, "PG"), [])


class TestLoad(unittest.TestCase):
    def test_missing_path_uses_defaults(self):
        lx, why = lexicon.load("/nope/lexicon.json")
        self.assertIn("default", why)
        self.assertIsNotNone(lx.match("fuck"))

    def test_malformed_file_falls_back_but_says_so(self):
        """A silently-default lexicon is a filter that ignores his edits, so the reason must carry."""
        import tempfile, os
        fd, p = tempfile.mkstemp(suffix=".json")
        os.write(fd, b"{not json")
        os.close(fd)
        try:
            lx, why = lexicon.load(p)
            self.assertIn("unreadable", why)
            self.assertIsNotNone(lx.match("fuck"))
        finally:
            os.unlink(p)


if __name__ == "__main__":
    unittest.main()


class SlurCategoryTests(unittest.TestCase):
    """The category was declared, wired end to end, and EMPTY until 2026-09-24.

    TIERS maps slur to severity 1 at every tier — the strictest rule in the whole profile table,
    the one thing muted unconditionally at G, PG and PG-13 alike — and DEFAULT_ENTRIES contained no
    slur at all, so every one passed through while the UI reported the film filtered. It was found
    by asking the matcher what it did with real words, not by reading the table, which had looked
    correct for weeks. These tests ask the same question every run."""

    def _mk(self, words):
        return [{"text": w, "start": i * 1.0, "end": i * 1.0 + 0.4} for i, w in enumerate(words)]

    def test_the_slur_category_is_not_empty(self):
        """The failure mode was an empty list behind a correct-looking table, so this asserts the
        substance rather than the wiring."""
        lx, _ = lexicon.load()
        slurs = [e for e in lexicon.DEFAULT_ENTRIES if e[1] == "slur"]
        self.assertGreaterEqual(len(slurs), 20)

    def test_every_tier_mutes_slurs_including_the_most_permissive(self):
        """PG-13 is the loosest tier and still mutes every slur. If this ever fails, the tier table
        and the entry list have drifted apart again."""
        lx, _ = lexicon.load()
        words = self._mk([e[0] for e in lexicon.DEFAULT_ENTRIES if e[1] == "slur"])
        for tier in ("G", "PG", "PG-13"):
            hits = lx.flagged(words, tier)
            self.assertEqual(len(hits), len(words), "%s missed %d" % (tier, len(words) - len(hits)))

    def test_slur_variants_are_caught_because_the_ASR_picks_a_spelling(self):
        """A word list only works if the transcriber's spelling hits an entry."""
        lx, _ = lexicon.load()
        for w in ("nigga", "niggas", "fags", "faggots", "retarded", "trannies", "gypped"):
            self.assertTrue(lx.flagged(self._mk([w]), "PG-13"), w)

    def test_a_slur_is_caught_whatever_its_case(self):
        lx, _ = lexicon.load()
        for w in ("Nigger", "FAGGOT", "ReTaRd"):
            self.assertTrue(lx.flagged(self._mk([w]), "PG-13"), w)

    def test_ordinary_words_that_merely_contain_a_listed_word_are_NOT_muted(self):
        """The matcher is word-exact and must stay that way: a substring matcher would mute
        `japan`, `cocktail`, `harass` and `Scunthorpe` in ordinary dialogue."""
        lx, _ = lexicon.load()
        traps = ["class", "classic", "assassin", "grass", "bass", "pass", "assume", "cocktail",
                 "shuttlecock", "Scunthorpe", "analysis", "therapist", "Dickens", "buttercup",
                 "Massachusetts", "document", "cockpit", "peacock", "harass", "canvass",
                 "japan", "japanese", "crackerjack", "gypsum", "cooperate", "coordinate", "scrap"]
        for tier in ("G", "PG", "PG-13"):
            hits = lx.flagged(self._mk(traps), tier)
            self.assertEqual(hits, [], "%s wrongly flagged %s"
                             % (tier, [h[1]["text"] for h in hits]))

    def test_slurs_carry_a_severity_a_reviewer_will_see_at_the_top_of_the_queue(self):
        for w, cat, sev, _v in lexicon.DEFAULT_ENTRIES:
            if cat == "slur":
                self.assertGreaterEqual(sev, 4, w)
