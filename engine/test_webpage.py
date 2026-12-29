"""The page's own rules (engine/web/picks.js, words.js): which switch says what, what Start sends,
what a film's line reads. Run in node where there is one; the pages themselves are looked at."""
import json
import os
import shutil
import subprocess
import unittest

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
NODE = shutil.which("node") or next((p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if os.path.exists(p)), None)


def run(script):
    code = "import * as pick from %s; import * as words from %s; const out = {}; %s; console.log(JSON.stringify(out));" % (
        json.dumps("file://" + WEB + "/picks.js"), json.dumps("file://" + WEB + "/words.js"), script)
    p = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr[-1500:])
    return json.loads(p.stdout)


GROUPS = """const G = [
  {key: "word:x", kind: "word", actions: ["keep", "mute"], choice: "mute", tags: [{id: "1", start: 10}, {id: "2", start: 20, choice: "keep"}, {id: "3", start: 30}]},
  {key: "scene:v", kind: "scene", actions: ["keep", "filter"], default: "filter", tags: [{id: "4", start: 60, end: 72}, {id: "5", start: 66, end: 66}]},
  {key: "sound:s", kind: "sound", actions: ["keep", "mute"], choice: "keep", count: 4, tags: []}];"""

COMMON = ["shit", "bitch", "ass", "piss", "crap", "hell"]


@unittest.skipUnless(NODE, "no node on this machine")
class PicksTests(unittest.TestCase):
    def test_the_switches_come_as_the_engine_has_them(self):
        got = run(GROUPS + "const p = pick.fromGroups(G); out.p = p; out.on = G.map((g) => pick.onCount(p, g)); out.o = pick.outcome(p, G);")
        self.assertEqual(got["p"], {"kinds": {"word:x": "mute", "scene:v": "filter", "sound:s": "keep"}, "singles": {"2": "keep"}})
        self.assertEqual(got["on"], [2, 2, 0])
        self.assertEqual(got["o"], {"black": 18, "words": 2, "sounds": 0}, "60 to 78 and 66 to 72 are one black screen")

    def test_a_kinds_switch_sets_every_entry_and_the_last_exception_is_the_kinds_switch(self):
        got = run(GROUPS + """const p = pick.fromGroups(G), g = G[0];
          out.off = pick.setKind(p, g, false); out.on = pick.setKind(p, g, true);
          let q = pick.setEntry(p, g, g.tags[0], false); out.two = q; q = pick.setEntry(q, g, g.tags[2], false); out.all = q;
          out.same = pick.equal(p, pick.setEntry(pick.setEntry(p, g, g.tags[0], false), g, g.tags[0], true)); out.moved = pick.equal(p, q);
          out.sound = pick.onCount(pick.setKind(p, G[2], true), G[2]); out.untouched = p.singles;""")
        self.assertEqual((got["off"]["kinds"]["word:x"], got["off"]["singles"]), ("keep", {}))
        self.assertEqual((got["on"]["kinds"]["word:x"], got["on"]["singles"]), ("mute", {}))
        self.assertEqual(got["two"]["singles"], {"1": "keep", "2": "keep"})
        self.assertEqual((got["all"]["kinds"]["word:x"], got["all"]["singles"]), ("keep", {}))
        self.assertEqual((got["same"], got["moved"], got["sound"]), (True, False, 4))
        self.assertEqual(got["untouched"], {"2": "keep"}, "what was saved is not changed by moving a switch")


@unittest.skipUnless(NODE, "no node on this machine")
class WordsTests(unittest.TestCase):
    def test_what_a_film_is_doing(self):
        got = run("""const f = (x, cur, armed) => words.phaseOf(x, cur, armed); out.p = [
          f({state: "failed"}, false, true), f({state: "pass1_running", pipeline: {}}, true, true),
          f({state: "pass1_running", pipeline: {waiting: {}}}, true, true), f({state: "pass1_queued", pipeline: {error: {}}}, false, true),
          f({state: "done"}, false, false), f({state: "unscanned", decide: "checking"}, false, true),
          f({state: "unscanned", decide: "none"}, false, true), f({state: "unscanned", decide: "needed"}, false, true),
          f({state: "pass1_queued", plan: {}}, false, true), f({state: "pass1_queued", plan: {}}, false, false)];""")
        self.assertEqual(got["p"], ["failed", "working", "waiting", "failed", "done", "checking", "unavailable", "ready", "queued", "ready"])

    def test_a_refused_edition_says_what_matters_first(self):
        got = run("""out.a = words.failure("output rejected: frame 7 is not black. Activate to try again."); out.b = words.failure("the NAS is full");
          out.c = words.failure(null); out.g = words.made("rendered A (2011) {edition-Filtered G (Theatrical)} [2160p].mkv");
          out.t = words.made("rendered A {edition-Filtered PG-13, also hell}.mkv").said; out.n = words.made("").file;""")
        self.assertEqual(got["a"], {"said": "The edition was made, but it did not pass its checks and was not uploaded.", "detail": "frame 7 is not black."})
        self.assertEqual((got["b"]["said"], got["c"]["said"]), ("The NAS is full.", "It failed."))
        self.assertEqual((got["g"]["said"], got["t"], got["n"]), ("The G edition is written.", "The PG-13 edition is written.", None))

    def test_a_swear_word_is_listed_with_stars(self):
        """Adam, 2026-12-28: "put * in the swear words in the places they're listed in expurgate".
        Asked of every word a switch can be named after, so a new one cannot come out plain."""
        import plan
        names = sorted({title for _key, title, _kinds in plan.FAMILIES.values()})
        got = run("""out.names = %s.map(words.starred); out.says = Object.values(words.LEVEL_SAYS); out.again = out.says.map(words.starred);
          out.row = words.starred("damn, goddamn, god"); out.left = ["Sexual Reference, other words", "Nudity & Immodesty", "Hello, class"].map(words.starred);
          out.file = words.starredTag("Hell or High Water (2016) {edition-Filtered PG, also hell, keeps damn+goddamn+god} [2160p].mkv");""" % json.dumps(names))
        for name, shown in zip(names, got["names"]):
            for word, seen in zip(name.split(", "), shown.split(", ")):
                self.assertEqual("*" in seen, word not in ("god", "jesus", "christ"), (word, seen))
                self.assertEqual((seen[0], seen[-1], len(seen)), (word[0], word[-1], len(word)))
        self.assertEqual(got["row"], "d**n, godd**n, god")
        self.assertEqual(got["left"], ["Sexual Reference, other words", "Nudity & Immodesty", "Hello, class"])
        self.assertEqual(got["says"], got["again"], "a level's description names no word plainly")
        self.assertEqual(got["file"], "Hell or High Water (2016) {edition-Filtered PG, also h**l, keeps d**n+godd**n+god} [2160p].mkv",
                         "a film's own title is not a list of swear words")

    def test_a_level_names_the_words_it_leaves_in(self):
        """Read off the word table: "crap" was named at G alone, where it is muted since 2026-12-29,
        and PG and PG-13 left it in without a word."""
        import lexicon
        severity = {word: (kind, level) for word, kind, level in (e[:3] for e in lexicon.DEFAULT_ENTRIES)}
        got = run("out.says = words.LEVEL_SAYS; out.shown = Object.fromEntries(%s.map((w) => [w, words.starred(w)]));" % json.dumps(COMMON))
        for level, says in got["says"].items():
            stay = next((s for s in says.split(".")[0].split("; ") if s.endswith(" stay")), "")
            kept = [w for w in COMMON if severity[w][1] < lexicon.TIERS[level][severity[w][0]]]
            self.assertEqual([w for w in COMMON if got["shown"][w] in stay], kept, level)

    def test_times_and_names(self):
        got = run("""out.d = [48, 365, 4320].map(words.duration); out.c = [65, 3725].map(words.clock); out.r = [6000, 7200, 1500].map(words.runtime);
          out.t = words.shortTitle({title: "Drive (2011) {edition-Theatrical} [2160p x].mkv"}); out.u = words.shortTitle({source_name: "Up.mkv"});""")
        self.assertEqual(got["d"], ["48s", "6m 05s", "1h 12m"])
        self.assertEqual((got["c"], got["r"]), (["1:05", "1:02:05"], ["1 hr 40 min", "2 hr", "25 min"]))
        self.assertEqual((got["t"], got["u"]), ("Drive (2011), Theatrical", "Up"))


class LevelsTests(unittest.TestCase):
    def test_the_page_says_each_level_there_is(self):
        import segmap
        with open(os.path.join(WEB, "words.js"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("LEVELS = %s;" % json.dumps(list(segmap.TIERS)), text)
        for tier in segmap.TIERS:
            self.assertIn('  "%s": "' % tier, text)


if __name__ == "__main__":
    unittest.main()
