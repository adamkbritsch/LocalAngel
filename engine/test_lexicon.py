"""Tests for lexicon.py. The variant tests encode the live-caught orthography failure."""
import os
import unittest

import lexicon
import slotfit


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

    def test_a_hyphenated_compound_reaches_the_listed_word_inside_it(self):
        # Live-caught 2026-12-28 on Pulp Fiction: "I've seen some crazy-ass shit" came through
        # as one token, the list knew no such form, and the tag VidAngel has for it silenced
        # 7.5 s of the scene instead of the word.
        lx = lexicon.Lexicon()
        self.assertEqual(lx.match("crazy-ass")[2], "ass")
        self.assertEqual(lx.match("Fine-ass,")[2], "ass")
        self.assertEqual(lx.match("mother-fucker")[2], "fuck")
        self.assertEqual(lx.match("pussy-mo")[2], "pussy")
        # A whole form on the list is still itself, and the stronger part wins.
        self.assertEqual(lx.match("half-breed")[2], lexicon.normalize("half-breed"))
        self.assertEqual(lx.match("god-damn")[2], "goddamn")
        self.assertEqual(lx.match("shit-ass")[2], "shit")
        # Not a way to hear the name of God in an ordinary word, and not for a plain word.
        self.assertIsNone(lx.match("god-given"))
        self.assertIsNone(lx.match("jesus-loving"))
        self.assertIsNone(lx.match("well-known"))
        self.assertIsNone(lx.match("-"))
        # The allow list still wins.
        self.assertIsNone(lexicon.Lexicon(allow=["crazy-ass"]).match("crazy-ass"))

    def test_the_form_pulp_fiction_shouts_is_on_the_list(self):
        # "Shut up, fuckhead!" was heard AND read and matched nothing.
        lx = lexicon.Lexicon()
        self.assertEqual(lx.match("fuckhead.")[2], "fuck")
        self.assertEqual(lx.match("Fuckheads")[2], "fuck")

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

    def test_g_mutes_every_listed_word(self):
        """"Crap" was its one exception until 2026-12-29: VidAngel marks it, and G takes whatever
        VidAngel marks. PG and PG-13 keep it."""
        lx = lexicon.Lexicon()
        for form, (cat, sev, _base) in lx.index.items():
            self.assertGreaterEqual(sev, lexicon.TIERS["G"][cat], form)
        for t, muted in (("G", 2), ("PG", 0), ("PG-13", 0)):
            self.assertEqual(len(lx.flagged([{"text": "Crap,"}, {"text": "crappy"}], t)), muted, t)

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


    def test_a_file_of_another_shape_falls_back_too(self):
        """Readable JSON that is no list of words stopped the scan with a TypeError."""
        import json, tempfile
        for doc in ([], "x", {"entries": 5}, {"entries": [["x", "crude", "3", []], ["x", "crude", 2, []]]},
                    {"entries": [["x", "crude"]]}, {"allow": 3}):
            with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
                json.dump(doc, f)
                f.flush()
                lx, why = lexicon.load(f.name)
            self.assertIn("unreadable", why, doc)
            self.assertIsNotNone(lx.match("fuck"))


class CensoredFormTests(unittest.TestCase):
    """Subtitles censor (2026-10-07), and whisper does now and then (2026-12-29)."""

    def setUp(self):
        self.lx, _ = lexicon.load(None)

    def test_a_masked_word_is_matched_by_its_visible_letters(self):
        hit = self.lx.match_any("sh*t")
        self.assertEqual((hit[0], hit[2], hit[3]), ("crude", "shit", True))

    def test_a_slur_is_chosen_only_when_nothing_else_fits(self):
        """"f***" fits a four-letter slur too; reading it so would mute it at every tier on a guess."""
        self.assertNotEqual(self.lx.match_any("f***")[0], "slur")

    def test_all_masks_is_nothing(self):
        self.assertIsNone(self.lx.match_any("****"))

    def test_an_ordinary_word_is_unaffected(self):
        self.assertIsNone(self.lx.match_any("hello"))
        self.assertEqual(self.lx.match_any("damn")[:3], self.lx.match("damn"))

    def test_a_word_whisper_wrote_with_stars_is_the_word_it_heard(self):
        """Seen 2026-12-29 in Drive's own sound: "Oh, f***." and "f*****g." for one word, heard twice."""
        for wrote, said in (("f***.", "fuck."), ("F***,", "Fuck,"), ("f*****g", "fucking"),
                            ("s**t.", "shit."), ("b****?", "bitch?"), ("f***ing", "fucking"),
                            ("a**hole", "asshole"), ("motherf*****s", "motherfuckers"), ("f**", "fuck")):
            self.assertEqual(lexicon.unstarred(wrote), said)
        for plain in ("just--", "****", "*", "f--", "2*3", "hello", "", None):
            self.assertEqual(lexicon.unstarred(plain), plain)

class DriveWordsTests(unittest.TestCase):
    def test_the_word_vidangel_takes_twice_in_drive_is_on_the_list(self):
        """MEASURED 2026-12-27: the list did not know it, so neither could be placed (a 7 s
        stretch was muted for one) and a black screen's caption printed it."""
        lx = lexicon.Lexicon()
        self.assertEqual(lx.match("pussy"), ("sexual", 3, "pussy"))
        self.assertEqual(lx.match("pussies")[2], "pussy")
        self.assertEqual(lx.match("whorehouse")[2], "whore")
        self.assertIsNone(lx.match("pussycat"))


class MissingWordTests(unittest.TestCase):
    """The list asked what it does with real words, 2026-12-28 (it was how the empty slur list was
    found). A word it does not know is never muted, never looked for on a second listen, and the
    VidAngel tag for it silences its whole slot."""

    def setUp(self):
        self.lx = lexicon.load(None)[0]

    def base(self, w):
        return (self.lx.match(w) or (None, None, None))[2]

    def test_the_spellings_of_words_it_has(self):
        for base, words in (
                ("goddamn", "goddam Goddam,"),
                ("fuck", "motherfucka mothafucka muthafuckas mothafucker motherfuck fuckface mindfuck"),
                ("shit", "chickenshit batshit shithole shitless shitfaced bullshitting dipshits"),
                ("ass", "badass smartass dumbasses jackasses asswipe"),
                ("piss", "pisses"), ("dick", "dickheads")):
            for w in words.split():
                self.assertEqual(self.base(w), base, w)

    def test_words_no_family_film_says(self):
        for w in ("cock", "cocks", "cocksucker", "cocksucking", "tits", "titties", "blowjob", "wanker",
                  "twat", "beaner", "dago", "injuns"):
            hit = self.lx.match(w)
            self.assertIsNotNone(hit, w)
            for tier in ("G", "PG"):
                self.assertGreaterEqual(hit[1], lexicon.TIERS[tier][hit[0]], "%s at %s" % (w, tier))

    def test_the_british_spelling_is_the_same_word_at_every_level(self):
        self.assertEqual(self.lx.match("arsehole")[:2], self.lx.match("asshole")[:2])
        self.assertEqual(self.lx.match("arsing"), self.lx.match("arse"))

    def test_the_word_vidangel_marks_with_the_other_one(self):
        """Pulp Fiction 2:01:30: VidAngel's leaf 97 stands on "Negro"; 7.5 s went silent for it."""
        self.assertEqual(self.lx.match("Negro,")[0], "slur")
        self.assertIn("negro", slotfit.kinds_for(97))

    def test_a_word_built_on_one_of_these_roots_is_that_word(self):
        """Nobody can list them all, and no ordinary word has these inside it."""
        for base, words in (
                ("fuck", "fuckery dumbfuck fucktard unfuckingbelievable absofuckinglutely fuckall "
                         "brainfucked motherfuckingest Fuckface."),
                ("shit", "shitstorm shitbag dogshit shitcan bullshitted shittiest batshit's shite"),
                ("bitch", "bitchass bitched bitchin'"), ("goddamn", "goddamnedest goddams"),
                ("ass", "assholery"), ("whore", "whoremonger")):
            for w in words.split():
                self.assertEqual(self.base(w), base, w)

    def test_the_rest_of_the_family_is_listed(self):
        """Pulp Fiction has "dickless", and the list did not."""
        for base, words in (("dick", "dickless dickwad dickish"), ("piss", "pissant pisser"),
                            ("ass", "half-assed assed lardass"), ("nigger", "niggah nigguh")):
            for w in words.split():
                self.assertEqual(self.base(w), base, w)

    def test_words_other_films_say(self):
        """Asked of the list, 2026-12-29: words neither of the first two films says, and it let them through."""
        for like, words in (
                ("asshole", "wiseass hardass kick-ass kickass tightasses asskicker ass-kicking asskicking assface"),
                ("damn", "damnedest damndest"), ("shit", "shat"), ("fuck", "mofo mofos"),
                ("prick", "boner boners hard-on hard-ons jizz jerkoff jerk-off jack-off schlong "
                          "dildo"),
                ("wanker", "wank wanks"), ("arse", "bollocks douchebag douchebags turd turds"),
                ("kike", "polack polacks chinaman chinamen greaseball greaseballs yid heebs")):
            for w in words.split():
                self.assertEqual((self.lx.match(w) or ())[:2], self.lx.match(like)[:2], w)
        self.assertEqual(self.lx.match("boobs")[:2], ("sexual", 2))     # a PG-13 film says it

    def test_the_endings_of_words_it_has(self):
        """The same words with another ending, asked of the list 2026-12-29: heard at every level."""
        for like, words in (
                ("damn", "damns"), ("hell", "hells hellhole hellholes"), ("crap", "crapped crapping crapper"),
                ("dick", "dicked dicking"), ("sexy", "sexier sexiest sexually"),
                ("whore", "whored whorish"), ("faggot", "faggotry"), ("wank", "wanked"), ("arse", "arsed"),
                ("jizz", "jizzed jizzing")):
            for w in words.split():
                self.assertEqual((self.lx.match(w) or ())[:2], self.lx.match(like)[:2], w)
        for w in ("craps", "goddess", "godly", "dicky", "shell", "hello", "Middlesex", "Pissarro"):
            self.assertIsNone(self.lx.match(w), w)          # "the craps table"
        self.assertEqual(slotfit._written_kinds(("p*ssy",)), {"pussy"})     # so "pissy" stays with VidAngel

    def test_a_word_with_an_innocent_use_is_left_to_vidangel(self):
        """cum laude, homo sapiens, doo-wop, the boob tube: muted only where a tag says so."""
        self.assertIsNone(self.lx.match("cum"))
        for w in ("homo", "homos", "wop", "queer", "queers", "kraut", "krauts", "boob", "pecker",
                  "tosser", "scumbag", "effing", "frigging", "hooker", "ho"):
            self.assertIsNone(self.lx.match(w), w)
            self.assertIn(w, slotfit._known_only_there(), w)

    def test_a_word_that_breaks_off_is_the_one_it_began(self):
        """"You motherf--": what can be nothing else. An ordinary beginning is left alone."""
        for base, words in (("fuck", "motherf-- motherf- Motherfu\u2014 motherfuc... fuc- fu- Fu\u2014 fu\u2026 f- F-- f\u2014"),
                            ("shit", "bullsh- Bullshi-- shi- shi\u2014"), ("ass", "assh\u2014 assho-"),
                            ("bitch", "bitc-"), ("goddamn", "goddam--")):
            for w in words.split():
                self.assertEqual((self.lx.match(w) or ("", 0, None))[2], base, w)
                self.assertEqual((self.lx.match_any(w) or ("", 0, None))[2], base, w)
        for w in "mother-- bull-- moth- as- it- b- s- di- cu- a-- Fu shi f fun- shin- F. for-- I- shift- fuch-".split():
            self.assertIsNone(self.lx.match(w), w)

    def test_two_ordinary_words_are_no_listed_one(self):
        words = [{"text": t, "start_cs": i * 30, "end_cs": i * 30 + 25} for i, t in enumerate(
            "You're too hard on him, he can't jerk off that jacket or jack off a car".split())]
        self.assertEqual(self.lx.flagged(words, "G"), [])

    def test_the_whole_dictionary_reads_as_before(self):
        """The roots may take no word of the machine's own dictionary along that is not one of them.
        Words of letters only: the Ally's also has "hell-cat" and "land-damn" (2026-12-29). It is twice as
        long as the Mac's, and what it has more of the word is written down here."""
        path = "/usr/share/dict/words"
        if not os.path.exists(path):
            self.skipTest("no dictionary on this machine")
        with open(path) as f:
            words = [w.strip() for w in f if w.strip().isalpha()]
        new = {w.lower() for w in words if self.lx.match(w) and lexicon.normalize(w) not in self.lx.index}
        self.assertEqual({w for w in new if not w.startswith(("whore", "goddam", "bitch"))}
                         - {"shitted", "shitten", "shittier", "shittiest", "shittiness", "shitheel", "bullshits",
                            "bullshitted", "outbitch"}, set())

    def test_innocent_neighbours_are_left_alone(self):
        for w in ("cumin", "cummings", "accumulate", "Saturday", "cucumber", "yiddish", "shatter",
                  "peacock", "cocktail", "cockpit", "Hancock", "tit", "title", "class", "assist", "Arsenal",
                  "Washita", "shiitake", "shittim", "shittle", "Bereshit", "barashit", "mackintoshite", "Yoshito", "niggardly", "niggle",
                  "doo-wop", "pisces", "Dickens", "shiitake", "bass", "harass", "Montenegro"):
            self.assertIsNone(self.lx.match(w), w)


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


class NameTests(unittest.TestCase):
    """"Dick" is also what a man is called: a film about one went silent at every mention of him."""

    def kept(self, line):
        words = [{"text": t, "start_cs": i * 30, "end_cs": i * 30 + 25} for i, t in enumerate(line.split())]
        return [bool(len(r) > 4 and r[4]) for r in lexicon.load(None)[0].flagged(words, "G")]

    def test_a_mans_name_is_heard(self):
        for line in ("Dick Tracy is here", "I read Moby Dick.", "Ask Dick about it", "Hello, Dick.",
                     "It was Dick's idea", "This is Uncle Dick", "we met Dick and Jane"):
            self.assertEqual(self.kept(line), [True], line)

    def test_anything_that_may_be_the_word_is_muted(self):
        for line in ("You dick.", "You Dick!", "don't be a Dick", "suck my Dick", "SUCK MY DICK", "Dick!",
                     "Dick, come here", "what a dick Tracy is", "a big Dick", "Dicks everywhere", "the Dick Tracy",
                     "Dick I said", "Shut up. Dick.", "Eat Dick"):
            self.assertEqual(self.kept(line), [False], line)


class ReverentDeityTests(unittest.TestCase):
    """At PG the deity floor is severity 1 and plain "god" is severity 1, so every occurrence was
    muted identically: "oh my god that hurt" and "God bless you", "god damn it" and "we pray to God
    for guidance". For a household filtering films to watch together that is not protective — a
    prayer scene becomes a run of silent gaps, and the one use of the word nobody objects to is the
    one the filter removed most often."""

    def _mk(self, s):
        return [{"text": w, "start_cs": i * 100, "end_cs": i * 100 + 40}
                for i, w in enumerate(s.split())]

    def _hits(self, s, tier="PG"):
        lx, _ = lexicon.load()
        return lx.flagged(self._mk(s), tier)

    def test_reverent_phrases_are_marked_reverent(self):
        for s in ("thank god you are safe", "god bless you", "we pray to god for guidance",
                  "the word of god", "in god we trust", "praise god", "god almighty"):
            hits = self._hits(s)
            self.assertTrue(hits, s)
            self.assertTrue(len(hits[0]) > 4 and hits[0][4], s)

    def test_exclamatory_phrases_are_not(self):
        """Absence of a marker means exclamatory, which is the safe default: an unmarked "oh my god"
        keeps being muted."""
        for s in ("oh my god that hurt", "god damn it", "oh my god", "god what a mess"):
            hits = self._hits(s)
            self.assertTrue(hits, s)
            self.assertFalse(len(hits[0]) > 4 and hits[0][4], s)

    def test_a_reverent_term_is_still_REPORTED_never_silently_kept(self):
        """The window rule is cheap and will be wrong in both directions, so the reviewer gets a
        card rather than a word that quietly went missing from the queue."""
        self.assertEqual(len(self._hits("god bless you")), 1)

    def test_the_marker_may_come_before_or_after(self):
        self.assertTrue(self._hits("thank god")[0][4])          # before
        self.assertTrue(self._hits("god bless")[0][4])          # after

    def test_a_marker_beyond_the_window_does_not_reach(self):
        """Two words catches "the word OF god" and stops short of dragging a marker in from the
        next sentence."""
        hits = self._hits("god what a terrible mess bless")
        self.assertFalse(len(hits[0]) > 4 and hits[0][4])

    def test_nothing_makes_a_SLUR_reverent(self):
        """Only the deity category is context-read. A slur next to the word `bless` is still a
        slur, and a rule that could be talked out of one would be the worst possible bug here."""
        hits = self._hits("god bless that nigger")
        slurs = [h for h in hits if h[2] == "slur"]
        self.assertEqual(len(slurs), 1)
        self.assertEqual(len(slurs[0]), 4)          # no reverent flag on a slur

    def test_profanity_beside_a_reverent_word_is_untouched(self):
        hits = self._hits("god bless this fucking mess")
        prof = [h for h in hits if h[2] == "profanity"]
        self.assertEqual(len(prof), 1)
        self.assertEqual(len(prof[0]), 4)

    def test_goddamn_is_its_own_entry_and_is_not_rescued_by_context(self):
        """It is severity 3 deity, and "goddamn" beside "bless" is still swearing."""
        hits = self._hits("goddamn it god bless")
        gd = [h for h in hits if h[1]["text"] == "goddamn"]
        self.assertTrue(gd)
        self.assertFalse(len(gd[0]) > 4 and gd[0][4])

    def reads_as_prayer(self, line):
        rows = [h for h in self._hits(line, "G") if h[2] == "deity"]
        self.assertTrue(rows, line)
        return [len(h) > 4 and bool(h[4]) for h in rows]

    def test_goddamn_is_no_prayer_whatever_stands_beside_it(self):
        """Pulp Fiction 1:53:46: "with a goddamn hand cannon" was read as a prayer for the word
        "hand", and only VidAngel's own tag muted it. The test above has "bless" three words off."""
        for line in ("with a goddamn hand cannon", "my goddamn house", "I love this goddamn car",
                     "will you goddammit", "bless your goddamned heart", "God damn your hands",
                     "Thank you, God damn it"):
            self.assertEqual(self.reads_as_prayer(line)[-1 if "Thank" not in line else 0], False, line)

    def test_an_everyday_word_near_it_makes_no_prayer(self):
        """Nobody looks at the card any more: what is read as a prayer is heard in the film."""
        for line in ("God, I love this song.", "Oh my God, will you stop?", "Jesus, give me your hand.",
                     "Take my word. Jesus!", "Christ, what a house.", "Oh God will you shut up",
                     "Jesus Christ, trust me", "Put your hands up! God!", "Jesus, son, slow down",
                     "I will, Jesus!", "For the love of God, stop!", "for the love of Christ",
                     "Holy Christ!", "Holy Jesus, look at that", "Thank you. God, that hurt.",
                     "I believe you. Christ.", "speak up, God"):
            self.assertNotIn(True, self.reads_as_prayer(line), line)

    def test_the_same_words_in_a_prayers_own_order_still_do(self):
        for line in ("the hand of God", "in God's hands", "the house of God", "it is God's will",
                     "God will provide", "God loves you", "a gift from God", "God's plan for us",
                     "I believe in God.", "I trust in Jesus", "the son of God", "God willing",
                     "I love God", "to serve God", "the love of God is with us", "He spoke to God",
                     "In God we trust.", "by the grace of God", "God spoke to him",
                     "Thank you, Jesus.", "Dear God, bless this house.", "Lord Jesus"):
            self.assertEqual(self.reads_as_prayer(line)[0], True, line)

    def test_the_window_helper_is_pure_and_handles_the_edges(self):
        words = self._mk("god")
        self.assertFalse(lexicon.reverent_use(words, 0))
        self.assertFalse(lexicon.reverent_use([], 0))
        self.assertFalse(lexicon.reverent_use(words, 99))
