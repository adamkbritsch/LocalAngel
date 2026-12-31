"""The page's own rules (engine/web/picks.js, words.js): which switch says what, what Start sends,
what a film's line reads. Run in node where there is one; the pages themselves are looked at."""
import json
import os
import re
import shutil
import struct
import subprocess
import unittest

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
NODE = shutil.which("node") or next((p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if os.path.exists(p)), None)


# As much of a browser as dom.js asks for to make a button.
PAGE = """globalThis.Node = class {}; globalThis.document = { createElement: (tag) => Object.assign(new Node(), { tag, kids: [], at: {}, setAttribute(k, v) { this.at[k] = v; }, append(k) { this.kids.push(k); } }) };
  const dom = await import(%s);""" % json.dumps("file://" + WEB + "/dom.js")


def run(script):
    code = "import * as pick from %s; import * as words from %s; const out = {}; %s; console.log(JSON.stringify(out));" % (
        json.dumps("file://" + WEB + "/picks.js"), json.dumps("file://" + WEB + "/words.js"), script)
    p = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr[-1500:])
    return json.loads(p.stdout)


GROUPS = """const G = [
  {key: "word:x", kind: "word", actions: ["keep", "mute"], default: "mute", tags: [{id: "1", start: 10, default: "mute"}, {id: "2", start: 20, default: "keep"}, {id: "3", start: 30, default: "mute"}]},
  {key: "scene:v", kind: "scene", actions: ["keep", "filter"], default: "filter", tags: [{id: "4", start: 60, end: 72, default: "filter"}, {id: "5", start: 66, end: 66, default: "filter"}]},
  {key: "sound:s", kind: "sound", actions: ["keep", "mute"], default: "keep", count: 4, tags: []}], none = pick.fromPlan(null);"""

# The same with a setting on two of the entries: "2" stays at PG, "5" goes.
SET = """G[0].tags[1].set = "mild"; G[1].tags[1].set = "fight";
  const at = (...on) => ({ G: on.includes("G"), PG: on.includes("PG") }), setting = (key, starts, without = starts) => ({ key, starts, without });
  const mild = setting("mild", at("G")), fight = setting("fight", at("G", "PG")), silly = setting("silly", at("G"));"""

# "5" starts on the rating at PG, which keeps it; without that it is filtered. PG-13 lets "2" stay, PG does not.
TRUST = SET + """Object.assign(G[1].tags[1], { default: "keep", judged: "PG", plain: "filter" }); Object.assign(G[0].tags[1], { PG: "mute" });
  const cut = setting("fight", { G: true, PG: "PG" }, { G: true, PG: true }), shots = setting("shots", { G: true, PG: "PG" }, { G: true, PG: false }), all = [mild, cut, silly, shots];
  const set = (p, x, l = "PG") => { const y = pick.settingOf(p, G, x, l); return [y.is, y.on, y.all]; };"""

COMMON = ["damn", "shit", "bitch", "ass", "piss", "crap", "hell"]


@unittest.skipUnless(NODE, "no node on this machine")
class PicksTests(unittest.TestCase):
    def test_with_nothing_switched_every_entry_stands_where_the_level_starts_it(self):
        got = run(GROUPS + """out.p = none; out.on = G.map((g) => pick.onCount(none, g)); out.o = pick.outcome(none, G);
          out.q = pick.fromPlan({groups: {"word:x": "keep"}, tags: {"4": "keep"}, rule: 2}); out.then = G.map((g) => pick.onCount(out.q, g));""")
        self.assertEqual(got["p"], {"kinds": {}, "singles": {}, "set": {}})
        self.assertEqual(got["on"], [2, 2, 0])
        self.assertEqual(got["o"], {"black": 18, "words": 2, "seen": 0, "sounds": 0}, "60 to 78 and 66 to 72 are one black screen")
        self.assertEqual((got["q"], got["then"]), ({"kinds": {"word:x": "keep"}, "singles": {"4": "keep"}, "set": {}}, [0, 1, 0]))

    def test_a_partly_on_kind_goes_on_whole_then_off_whole(self):
        got = run(GROUPS + """const g = G[0]; out.is = [[2, 3], [3, 3], [0, 3], [0, 0]].map(([on, all]) => pick.stands(on, all));
          const on = pick.setKind(none, g, true), off = pick.setKind(on, g, false);
          out.on = on; out.off = off; out.n = [pick.onCount(on, g), pick.onCount(off, g)]; out.sound = pick.onCount(pick.setKind(none, G[2], true), G[2]);""")
        self.assertEqual(got["is"], ["part", True, False, False])
        self.assertEqual((got["on"], got["off"]), ({"kinds": {"word:x": "mute"}, "singles": {}, "set": {}}, {"kinds": {"word:x": "keep"}, "singles": {}, "set": {}}))
        self.assertEqual((got["n"], got["sound"]), ([3, 0], 4))

    def test_a_locked_one_stays_where_it_is(self):
        got = run(GROUPS + """G[0].tags[0].locked = true; const g = G[0], a = g.tags[0], b = g.tags[1], act = pick.onAction(g);
          a.default = act; const off = pick.setKind(none, g, false); out.off = [pick.isOn(off, g, a), pick.isOn(off, g, b)];
          out.single = [pick.setEntry(none, g, a, false) === none, pick.pressEntry(none, g, a, false) === none, pick.isOn(pick.fromPlan({tags: {[a.id]: "keep"}}), g, a)];
          const all = {...g, tags: g.tags.map((t) => ({...t, locked: true, default: act}))}; out.row = [pick.immovable(g), pick.immovable(all), pick.rowOf(pick.setKind(none, all, false), all)];""")
        self.assertEqual(got["off"], [True, False])
        self.assertEqual(got["single"], [True, True, True])
        self.assertEqual(got["row"], [False, True, True])

    def test_a_word_in_the_picture_is_counted_apart_from_the_muted(self):
        got = run(GROUPS + """G[0].tags[0].seen = G[0].tags[1].seen = true; const off = pick.setEntry(none, G[0], G[0].tags[0], false);
          out.o = [none, off, pick.setKind(none, G[0], true)].map((p) => { const o = pick.outcome(p, G); return [o.words, o.seen]; });
          out.s = [G[0], G[1]].map((g) => pick.seenIn(none, g));
          G[0].tags[0].said = true; const b = pick.outcome(none, G); out.both = [b.words, b.seen];""")
        self.assertEqual(got["o"], [[1, 1], [1, 0], [1, 2]])
        self.assertEqual(got["both"], [2, 1], "one that is said as well is muted and covered")
        self.assertEqual(got["s"], [{"all": 2, "on": 1}, {"all": 0, "on": 0}])

    def test_two_black_screens_a_slot_apart_are_counted_as_the_one_they_become(self):
        """edges.joined. The page says "black screen for up to", and the film would have been black for longer."""
        got = run("""const at = (starts, more) => ({ key: "scene:v", kind: "scene", actions: ["keep", "filter"], default: "filter", tags: starts.map((s) => ({ id: "s" + s, start: s, default: "filter" })), ...more });
          const flag = { key: "word:x", kind: "word", actions: ["keep", "mute"], default: "keep", tags: [{ id: "f", start: 24, seen: true, symbol: true, default: "mute" }] };
          const black = (...groups) => pick.outcome(pick.fromPlan(null), groups).black;
          out.b = [black(at([0, 12])), black(at([0, 18])), black(at([0]), at([12], { key: "scene:w" })), black(at([12, 0, 24])), black(at([12]), flag)];""")
        self.assertEqual(got["b"], [18, 12, 18, 30, 12], "a flag is black for its own time alone")

    def test_a_flag_somebody_switches_on_is_a_black_screen_and_no_word(self):
        """Nothing is looked for in the picture then (written.symbol): the whole screen is black for its time."""
        got = run(GROUPS + """G[0].tags[1].seen = G[0].tags[1].symbol = true; const on = pick.setEntry(none, G[0], G[0].tags[1], true);
          out.o = [none, on].map((p) => pick.outcome(p, G)); out.s = pick.seenIn(on, G[0]);""")
        self.assertEqual(got["o"], [{"black": 18, "words": 2, "seen": 0, "sounds": 0}, {"black": 24, "words": 2, "seen": 0, "sounds": 0}])
        self.assertEqual(got["s"], {"all": 0, "on": 0})

    def test_only_what_he_switched_is_kept_and_a_level_moves_the_rest(self):
        got = run(GROUPS + """const g = G[0], p = pick.setEntry(none, g, g.tags[1], true), up = {...g, tags: g.tags.map((t) => ({...t, default: "keep"}))};
          out.p = p; out.now = pick.onCount(p, g); out.then = pick.onCount(p, up);
          out.back = pick.setEntry(p, g, g.tags[1], false); out.row = pick.setKind(pick.setKind(none, G[1], false), G[1], true);
          out.under = pick.setEntry(pick.setKind(none, g, false), g, g.tags[0], true); out.none = none;""")
        self.assertEqual((got["p"], got["now"], got["then"]), ({"kinds": {}, "singles": {"2": "mute"}, "set": {}}, 3, 1))
        self.assertEqual((got["back"], got["row"]), (got["none"], got["none"]), "back where the level has it is not switched")
        self.assertEqual(got["under"], {"kinds": {"word:x": "keep"}, "singles": {"1": "mute"}, "set": {}})
        self.assertEqual(got["none"], {"kinds": {}, "singles": {}, "set": {}}, "what was saved is not changed by moving a switch")

    def test_a_setting_shows_how_its_entries_stand_and_moves_them_all(self):
        got = run(GROUPS + SET + """const is = (p, s, l) => { const x = { ...s, ...pick.settingOf(p, G, s, l) }; if (x.starts !== s.starts) throw "its levels are gone"; return [x.on, x.all, x.is]; };
          out.none = [is(none, mild, "PG"), is(none, fight, "PG"), is(none, silly, "G"), is(none, silly, "PG")];
          const on = pick.moveSetting(none, G, mild, true, "PG"); out.on = [on, is(on, mild, "PG"), pick.onCount(on, G[0])];
          out.back = pick.moveSetting(on, G, mild, false, "PG");
          const one = pick.setEntry(on, G[0], G[0].tags[1], false); out.one = [one.singles, is(one, mild, "PG")]; out.again = pick.moveSetting(one, G, mild, true, "PG");
          const s = pick.moveSetting(none, G, silly, true, "PG"); out.silly = [s, is(s, silly, "PG"), pick.moveSetting(s, G, silly, false, "PG")];""")
        self.assertEqual(got["none"], [[0, 1, False], [1, 1, True], [0, 0, True], [0, 0, False]])
        self.assertEqual(got["on"], [{"kinds": {}, "singles": {}, "set": {"mild": True}}, [1, 1, True], 3])
        self.assertEqual(got["back"], {"kinds": {}, "singles": {}, "set": {}}, "back where the level has it, it is one nobody moved")
        self.assertEqual(got["one"], [{"2": "keep"}, [0, 1, True]], "one switched singly stands above its setting, which stays where it was put")
        self.assertEqual(got["again"], got["on"][0], "and the setting's own press takes it back")
        self.assertEqual(got["silly"], [{"kinds": {}, "singles": {}, "set": {"silly": True}}, [0, 0, True], {"kinds": {}, "singles": {}, "set": {}}])

    def test_a_setting_reaches_into_a_kind_that_was_switched_whole_and_leaves_its_other_entries(self):
        got = run(GROUPS + SET + """const off = pick.setKind(none, G[0], false), p = pick.moveSetting(off, G, mild, true, "PG");
          out.p = p; out.is = G[0].tags.map((t) => pick.isOn(p, G[0], t)); out.row = pick.moveSetting(pick.setKind(none, G[1], false), G, fight, false, "PG");""")
        self.assertEqual((got["p"], got["is"]), ({"kinds": {}, "singles": {"1": "keep", "3": "keep"}, "set": {"mild": True}}, [False, True, False]))
        self.assertEqual(got["row"], {"kinds": {}, "singles": {"4": "keep"}, "set": {"fight": False}}, "5 is the setting's, 4 stays as the kind had it")

    def test_the_list_is_switched_against_the_setting_not_against_the_level(self):
        got = run(GROUPS + SET + """const on = pick.moveSetting(none, G, mild, true, "PG");
          out.off = pick.setKind(on, G[0], false); out.back = pick.setKind(out.off, G[0], true); out.kept = pick.setKind(pick.setKind(on, G[2], true), G[2], false);""")
        self.assertEqual(got["off"], {"kinds": {"word:x": "keep"}, "singles": {}, "set": {"mild": True}})
        self.assertEqual((got["back"], got["kept"]), ({"kinds": {}, "singles": {}, "set": {"mild": True}},) * 2, "every one on is where the setting has them")

    def test_a_picked_level_takes_the_settings_back_and_leaves_the_list(self):
        got = run(GROUPS + SET + """const p = pick.setWording(pick.moveSetting(pick.setEntry(none, G[1], G[1].tags[0], false), G, silly, true, "PG"), "G", "PG");
          out.p = p; out.told = [pick.wording(p, "PG"), pick.wording(none, "PG"), pick.wording(p, "PG-13")]; out.level = pick.leveled(p); out.all = pick.fromPlan(null);
          out.own = pick.setWording(p, "PG", "PG").set; out.same = [pick.equal(p, pick.leveled(p)), pick.equal(p, pick.fromPlan({ groups: p.kinds, tags: p.singles, set: p.set }))];""")
        self.assertEqual(got["p"], {"kinds": {}, "singles": {"4": "keep"}, "set": {"silly": True, "wording": "G"}})
        self.assertEqual((got["told"], got["own"]), (["G", "PG", "G"], {"silly": True}))
        self.assertEqual(got["level"], {"kinds": {}, "singles": {"4": "keep"}, "set": {}})
        self.assertEqual(got["same"], [False, True], "a moved setting is a change, and what is sent comes back the same")


@unittest.skipUnless(NODE, "no node on this machine")
class TrustTests(unittest.TestCase):
    """Shown, PG-13, PG and Censored (user-dictated 2026-12-31): what plan.py decides, before anything is sent."""

    def test_a_setting_has_four_positions_and_a_rating_goes_by_the_engines_answers(self):
        got = run(GROUPS + TRUST + """out.start = [set(none, cut), set(none, cut, "G"), set(none, shots)];
          out.moved = [true, false, "PG", "PG-13"].map((v) => { const p = pick.moveSetting(none, G, cut, v, "PG"); return [p.set, set(p, cut), pick.rowOf(p, G[1])]; });
          out.word = ["PG", "PG-13"].map((v) => { const m = pick.moveSetting(none, G, mild, v, "PG"); return [m.set, set(m, mild)]; }); out.was = set(none, mild);""")
        self.assertEqual(got["start"], [["PG", 0, 1], [True, 0, 1], ["PG", 0, 0]])
        self.assertEqual(got["moved"], [[{"fight": True}, [True, 1, 1], True], [{"fight": False}, [False, 0, 1], None], [{}, ["PG", 0, 1], "PG"],
                                        [{"fight": "PG-13"}, ["PG-13", 0, 1], "PG-13"]], "the level's own is no move, the other rating is one")
        self.assertEqual((got["was"], got["word"]), ([False, 0, 1], [[{"mild": "PG"}, ["PG", 1, 1]], [{"mild": "PG-13"}, ["PG-13", 0, 1]]]),
                         "one the level starts off can be put on either, and each has its own answer")

    def test_the_toggle_puts_the_five_on_the_rating_and_takes_everything_off_it(self):
        got = run(GROUPS + TRUST + """const is = (p, l = "PG") => pick.trustIs(p, G, all, l), to = (p, on, l = "PG") => pick.trustAll(p, G, all, on, l);
          const off = to(none, false), one = pick.moveSetting(none, G, cut, true, "PG"), hand = pick.setKind(pick.moveSetting(none, G, mild, "PG-13", "PG"), G[0], "PG");
          out.none = [is(none), is(none, "G"), pick.trustIs(none, G, [mild, silly], "PG")];
          out.off = [off, is(off), set(off, cut), set(off, shots)]; out.on = to(off, true); out.one = [is(one), to(one, true)];
          out.hand = to(hand, false); const g = to(none, true, "G"); out.g = [g.set, is(g, "G"), to(g, false, "G").set];
          const other = pick.moveSetting(none, G, cut, "PG-13", "PG"); out.other = [is(other), to(other, true).set]; out.told = to(pick.setWording(none, "PG-13", "PG"), false).set;
          out.keeps = to(pick.setEntry(pick.setKind(none, G[2], true), G[1], G[1].tags[0], false), false);""")
        empty = {"kinds": {}, "singles": {}, "set": {}}
        self.assertEqual(got["none"], [True, False, None], "on at PG, off at G, and not there where nothing stands under it")
        self.assertEqual(got["off"], [dict(empty, set={"trust": False}), False, [True, 1, 1], [False, 0, 0]], "where the level has them without it")
        self.assertEqual(got["on"], empty)
        self.assertEqual(got["one"], ["part", empty], "partly on goes on for all of them")
        self.assertEqual(got["hand"], dict(empty, set={"trust": False}), "what was put on a rating by hand goes back too")
        self.assertEqual(got["g"], [{"fight": "PG", "shots": "PG"}, True, {}], "G is no rating: the nearest to it")
        self.assertEqual(got["other"], [True, {"fight": "PG-13"}], "one on the other rating is on, and stays there")
        self.assertEqual(got["told"], {"trust": False, "wording": "PG-13"}, "the wording is called by a level too, and is no position")
        self.assertEqual(got["keeps"], {"kinds": {"sound:s": "mute"}, "singles": {"4": "keep"}, "set": {"trust": False}}, "what he switched otherwise stays")

    def test_a_row_and_a_shelf_have_the_same_four_and_a_single_entry_is_stronger(self):
        got = run(GROUPS + TRUST + """const row = (p, i) => [pick.rowOf(p, G[i]), pick.onCount(p, G[i])];
          out.start = [0, 1, 2].map((i) => row(none, i)); const w = pick.setKind(none, G[0], "PG"); out.word = [w.kinds, row(w, 0), row(pick.setKind(none, G[0], "PG-13"), 0)];
          const one = pick.setEntry(w, G[0], G[0].tags[1], false); out.one = [one, row(one, 0)]; out.back = pick.setEntry(one, G[0], G[0].tags[1], true);
          const all4 = (to) => { const p = pick.setShelf(none, G, to); return [pick.shelfOf(p, G), p.kinds]; }; out.shelf = [pick.shelfOf(none, G), ...[false, "PG-13", "PG", true].map(all4)];
          out.same = pick.setKind(none, G[1], "PG"); out.other = pick.setKind(none, G[1], "PG-13").kinds; out.level = pick.leveled(one);
          G[1].tags[1].default = "filter"; delete G[1].tags[1].plain; out.on = pick.setKind(none, G[1], true);""")
        self.assertEqual(got["start"], [[None, 2], ["PG", 1], [False, 0]])
        self.assertEqual(got["word"], [{"word:x": "PG"}, ["PG", 3], ["PG-13", 2]])
        self.assertEqual(got["one"], [{"kinds": {"word:x": "PG"}, "singles": {"2": "keep"}, "set": {}}, ["PG", 2]])
        self.assertEqual(got["back"], {"kinds": {"word:x": "PG"}, "singles": {}, "set": {}})
        self.assertEqual(got["shelf"][0], {"is": None, "some": [True, "PG", False]}, "none of its own, and which there are")
        self.assertEqual([s[0]["is"] for s in got["shelf"][1:]], [False, "PG-13", "PG", True])
        self.assertEqual(got["same"], {"kinds": {}, "singles": {}, "set": {}}, "it stood there")
        self.assertEqual(got["other"], {"scene:v": "PG-13"})
        self.assertEqual(got["level"], {"kinds": {}, "singles": {"2": "keep"}, "set": {}}, "a level puts every switch where it has it; a single entry stays")
        self.assertEqual(got["on"]["kinds"], {"scene:v": "filter"}, "Censored is another position than a rating that happens to censor all")

    def test_the_control_has_four_and_the_chosen_one_answers_too(self):
        got = run(PAGE + """const said = [], positions = words.positions(false), box = dom.three("x", "PG-13", (v) => said.push(v), { positions }), none = dom.three("x", null, () => {}, { positions, some: [false, "PG-13"] });
          const of = (b) => b.kids.map((k) => [k.kids.join(""), k.at["aria-checked"], k.className || k.at.class || ""]);
          for (const b of box.kids) b.onclick({ detail: 1 }); out.said = said; out.box = of(box); out.none = of(none);""")
        self.assertEqual(got["said"], [False, "PG-13", "PG", True])
        self.assertEqual([b[:2] for b in got["box"]], [["Shown", "false"], ["PG-13", "true"], ["PG", "false"], ["Censored", "false"]])
        self.assertEqual([[w in b[2].split() for w in ("trust", "some")] for b in got["none"]], [[False, True], [True, True], [True, False], [False, False]])

    def test_a_scene_is_not_decided_before_the_film_is_processed(self):
        """The rating decides then. Until then: no side chosen, and an estimate. By hand it can be set before and after (2026-12-30)."""
        got = run(GROUPS + """const v = { key: "scene:f", kind: "scene", actions: ["keep", "filter"], default: "filter", tags: [
            { id: "a", start: 1, default: "keep", judged: "PG", open: true, set: "fight" }, { id: "b", start: 2, default: "filter", judged: "PG", open: true, set: "fight" }, { id: "c", start: 3, default: "filter", judged: "PG", set: "fight" }] };
          const [a, b, c] = v.tags, all = [v, G[0]], fight = { key: "fight", starts: { PG: "PG" }, without: { PG: false } };
          const at = (p, g = v) => [g.tags.map((t) => (pick.undecided(p, g, t) ? null : pick.isOn(p, g, t))), pick.settingOf(p, all, fight, "PG")];
          out.before = [at(none), pick.openIn(none, all), pick.openIn(none, [G[0]]), pick.openIn(none, all, "mild"), pick.rowOf(none, v)];
          const same = pick.pressEntry(none, v, b, true), other = pick.pressEntry(same, v, a, true), both = pick.pressEntry(pick.pressEntry(none, v, a, false), v, b, true);
          out.hand = [same.singles, at(same), other.singles, pick.pressEntry(other, v, a, false).singles, [both.singles, at(both)[1].about]];
          out.again = [pick.pressEntry(same, v, b, true), pick.pressEntry(none, v, c, true), pick.pressEntry(pick.pressEntry(none, v, c, false), v, c, false)].map((p) => pick.equal(p, none));
          const off = pick.setKind(none, v, false); out.off = [at(off), pick.pressEntry(off, v, a, true).singles, pick.equal(pick.pressEntry(pick.pressEntry(off, v, a, true), v, a, true), off)];
          const g = { ...v, tags: [{ ...a, open: undefined, default: "filter", why: "He is tied up." }, { ...b, open: undefined, default: "keep", why: "A game." }, { ...c, why: "A child." }] }, read = (p) => [at(p, g)[0], g.tags.map((t) => pick.byRating(p, g, t))];
          out.after = [read(none), pick.openIn(none, [g]), read(same), read(pick.pressEntry(none, g, g.tags[0], false)), pick.equal(pick.pressEntry(none, g, g.tags[0], true), none), pick.equal(pick.pressEntry(pick.pressEntry(none, g, g.tags[0], false), g, g.tags[0], false), none)];
          out.says = [words.censored({ on: 19, all: 1112, about: true }), words.censored({ on: 19, all: 112 }), words.sides(false), words.sides(true), words.LATER];""")
        trust = {"all": 3, "on": 2, "about": True, "is": "PG"}
        self.assertEqual(got["before"], [[[None, None, True], trust], True, False, False, "PG"], "a hard rule has settled the third")
        self.assertEqual(got["hand"], [{"b": "filter"}, [[None, True, True], trust], {"a": "filter", "b": "filter"}, {"a": "keep", "b": "filter"}, [{"a": "keep", "b": "filter"}, False]],
                         "set by hand is set, also where the estimate says the same")
        self.assertEqual(got["again"], [True, True, True], "the side it was put on, pressed again, gives it back")
        self.assertEqual(got["off"], [[[False] * 3, {"all": 3, "on": 0, "about": False, "is": False}], {"a": "filter"}, True], "off the middle position nothing is open")
        self.assertEqual(got["after"], [[[True, False, True], [True] * 3], False, [[True, True, True], [True, False, True]], [[False, False, True], [False, True, True]], True, True])
        self.assertEqual(got["says"], ["about 19 of 1,112 censored", "19 of 112 censored", [[False, "Shown"], [True, "Censored"]], [[False, "Heard"], [True, "Censored"]], "Decided during processing"])

    def test_a_switch_says_what_happens_to_the_thing(self):
        """Shown or heard, the two ratings, censored (2026-12-31); in the code the first and the last are False and True."""
        got = run(GROUPS + """G[0].tags.forEach((t) => { t.set = "w"; }); G[1].tags.forEach((t) => { t.set = "v"; });
          out.kinds = [G[0], G[1], G[2]].map((g) => pick.mostlyHeard([g])); out.sets = ["w", "v", "none"].map((k) => pick.mostlyHeard(G, k)); out.even = pick.mostlyHeard([{ kind: "word", tags: [{}] }, { kind: "scene", tags: [{}] }]);
          const w = (o) => ({ kind: "word", tags: [o] }); out.seen = [w({ seen: true }), w({ seen: true, said: true }), w({})].map((g) => pick.mostlyHeard([g]));
          out.names = [true, false].map((heard) => words.positions(heard)); out.silly = words.SILLY;
          out.mode = ["G", "PG", "PG-13"].map((l) => words.selective(pick.ratingOf(l))); out.count = words.censored({ on: 3, all: 5 });""")
        self.assertEqual((got["kinds"], got["sets"], got["even"]), ([True, False, True], [True, False, False], False), "as many of each, or none at all: shown")
        self.assertEqual(got["seen"], [False, True, True], "a word that only stands in the picture is shown")
        self.assertEqual(got["names"], [[[False, w], ["PG-13", "PG-13"], ["PG", "PG"], [True, "Censored"]] for w in ("Heard", "Shown")], "all four on every switch")
        self.assertEqual(got["silly"], [[False, "Plain"], [True, "Silly"]])
        self.assertEqual((got["mode"], got["count"]), (["Selective AI Censoring - PG", "Selective AI Censoring - PG", "Selective AI Censoring - PG-13"], "3 of 5 censored"))

    def test_the_old_name_stands_nowhere_on_the_page(self):
        web = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
        for name in sorted(n for n in os.listdir(web) if n.endswith((".js", ".html"))):
            with open(os.path.join(web, name), encoding="utf-8") as f:
                text = re.sub(r"(?m)(^|\s)//.*$|/\*(?s:.*?)\*/", " ", f.read())
            self.assertEqual(re.findall(r".{0,40}\bTrust\b.{0,20}", text), [], name)


@unittest.skipUnless(NODE, "no node on this machine")
class LevelTests(unittest.TestCase):
    """The level already picked, pressed again, takes back what he switched (user-dictated 2026-12-29)."""

    def test_the_picked_one_answers_a_press_where_it_has_an_answer(self):
        got = run(PAGE + """const said = [], box = (again) => dom.choice("x", [["G", "G"], ["PG", "PG"]], "PG", (v) => said.push("pick " + v), null, again).kids;
          const [g, pg] = box((v) => said.push("again " + v)), [, quiet] = box();
          pg.onclick({ detail: 1 }); pg.onclick({ detail: 0 }); pg.onclick({ detail: 2 }); g.onclick({ detail: 1 }); g.onclick({ detail: 2 }); quiet.onclick({ detail: 1 });
          out.said = said; const held = (key, repeat) => { let no = false; pg.onkeydown({ key, repeat, preventDefault: () => { no = true; } }); return no; };
          out.held = [held("Enter", false), held("Enter", true), held("Tab", true)];""")
        self.assertEqual(got["said"], ["again PG", "again PG", "pick G", "pick G"], "a mouse, a key, and not the second click of a double click")
        self.assertEqual(got["held"], [False, True, False], "a key held down is one press")

    def test_nothing_switched_is_what_a_level_starts_with(self):
        got = run(GROUPS + """const p = pick.setEntry(pick.setKind(none, G[1], false), G[0], G[0].tags[0], false);
          out.moved = !pick.equal(p, none); out.back = pick.equal(pick.fromPlan(null), none); out.on = G.map((g) => pick.onCount(pick.fromPlan(null), g));""")
        self.assertEqual((got["moved"], got["back"], got["on"]), (True, True, [2, 2, 0]))


@unittest.skipUnless(NODE, "no node on this machine")
class WordsTests(unittest.TestCase):
    def test_what_a_film_is_doing(self):
        got = run("""const f = (x, cur, active) => words.phaseOf({ active, ...x }, cur); out.p = [
          f({state: "failed"}, false, false), f({state: "pass1_running", pipeline: {}}, true, true),
          f({state: "pass1_running", pipeline: {waiting: {}}}, true, true), f({state: "pass1_queued", pipeline: {error: {}}}, false, false),
          f({state: "done"}, false, false), f({state: "unscanned", decide: "checking"}, false, false),
          f({state: "unscanned", decide: "none"}, false, false), f({state: "unscanned", decide: "needed"}, false, false),
          f({state: "pass1_queued", plan: {}}, false, true), f({state: "pass1_queued", plan: {}}, false, false),
          f({state: "pass2_running", plan: {}, pipeline: {}}, true, false)];""")
        self.assertEqual(got["p"], ["failed", "working", "waiting", "failed", "done", "checking", "unavailable", "ready", "queued", "ready", "stopping"])

    def test_a_refused_edition_says_what_matters_first(self):
        got = run("""out.a = words.failure("output rejected: frame 7 is not black. Activate to try again."); out.b = words.failure("the NAS is full");
          out.c = words.failure(null); out.g = words.made("rendered A (2011) {edition-Filtered G (Theatrical)} [2160p].mkv");
          out.t = words.made("rendered A {edition-Filtered PG-13, also hell}.mkv").said; out.n = words.made("").file;""")
        self.assertEqual(got["a"], {"said": "The edition was made, but it did not pass its checks and was not uploaded.", "detail": "frame 7 is not black."})
        self.assertEqual((got["b"]["said"], got["c"]["said"]), ("The NAS is full.", "It failed."))
        self.assertEqual((got["g"]["said"], got["t"], got["n"]), ("The G edition is written.", "The PG-13 edition is written.", None))

    def test_a_finished_film_names_every_level_it_was_made_at(self):
        got = run("out.o = [['G'], ['G', 'PG'], ['G', 'PG', 'PG-13'], [], undefined].map(words.madeAt);")
        self.assertEqual(got["o"], ["Filtered at G", "Filtered at G and PG", "Filtered at G, PG and PG-13", "Filtered edition written", "Filtered edition written"])

    def test_a_swear_word_is_listed_with_stars(self):
        """Decided 2026-12-28: wherever a swear word is listed, it is written with stars. Asked of every word a switch can be named after, so a new one cannot come out plain."""
        import plan
        import starred
        names = sorted({title for _key, title, _kinds in plan.FAMILIES.values()})
        got = run("""out.names = %s.map(words.starred); out.says = Object.values(words.LEVEL_SAYS); out.again = out.says.map(words.starred);
          out.row = words.starred("damn, goddamn, god"); out.left = ["Sexual Reference, other words", "Nudity & Immodesty", "Hello, class"].map(words.starred);
          out.file = words.starredTag("Hell or High Water (2016) {edition-Filtered PG, also hell, keeps damn+goddamn+god} [2160p].mkv");""" % json.dumps(names))
        for name, shown in zip(names, got["names"]):
            for word, seen in zip(name.split(", "), shown.split(", ")):
                self.assertEqual("*" in seen, word not in ("god", "jesus", "christ"), (word, seen))
                self.assertEqual((seen[0], seen[-1], len(seen)), (word[0], word[-1], len(word)))
                self.assertEqual(seen, word if word in ("god", "jesus", "christ") else starred.starred(word), "as the engine writes it")
                self.assertTrue(seen.count("*") < 2 or word.startswith("n"), "one star, but for a slur")
        self.assertEqual(got["row"], "d*mn, godd*mn, god")
        self.assertEqual(got["left"], ["Sexual Reference, other words", "Nudity & Immodesty", "Hello, class"])
        self.assertEqual(got["says"], got["again"], "a level's description names no word plainly")
        self.assertEqual(got["file"], "Hell or High Water (2016) {edition-Filtered PG, also h*ll, keeps d*mn+godd*mn+god} [2160p].mkv",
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

    def test_a_setting_says_the_words_that_stand_under_it(self):
        """Read off the word table, as the levels' own lines are."""
        import lexicon
        import plan
        import vidalign
        got = run("out.says = words.SETTING_SAYS; out.every = words.EVERY_LEVEL; out.again = Object.values(out.says).concat(out.every).map(words.starred); out.told = words.WORDINGS.map((w) => w[0]);"
                  "out.shown = Object.fromEntries(%s.map((w) => [w, words.starred(w)]));" % json.dumps(COMMON + ["goddamn", "fuck", "jesus", "christ"]))
        lx, says = lexicon.Lexicon(), got["says"]
        self.assertEqual(set(says), set(plan.SETTINGS) - {"silly", "shots"}, "every setting has its line, and no line is left over")
        two = run('''out.two = [[true, false].map(words.sillySays), [true, "PG-13", "PG", false].map(words.shotsSay)];''')
        self.assertEqual(len(set(two["two"][0])), 2, "it says what it does, in each position")
        shot = dict(zip((True, "PG-13", "PG", False), two["two"][1]))
        self.assertNotEqual(shot[True], shot[False])
        for level in ("G", "PG", "PG-13"):
            for rating in plan.RATED:
                heard = plan.no_shots({"set": {"shots": rating}, "rule": plan.RULE}, level)
                self.assertEqual(shot[rating], shot[heard], "a rating promises no sound the film does not have")
        levels = run("out.says = words.LEVEL_SAYS;")["says"]
        without = {k: plan.setting({"set": {"trust": False}, "rule": plan.RULE}, "PG-13", k) for k in ("violence", "graphic", "drugs", "medical")}
        self.assertEqual(without, {"violence": None, "graphic": True, "drugs": True, "medical": True}, "and the level's own words hold with Trust off too:")
        self.assertIn("so are nudity, sex, graphic violence, drugs and medical scenes, except, with Selective AI Censoring on,", levels["PG-13"])
        self.assertIn("non-graphic violence, immodesty and kissing stay where nothing worse is described", levels["PG-13"])
        self.assertEqual(got["again"], list(says.values()) + [got["every"]], "none names a swear word plainly")
        self.assertEqual(got["told"], ["G", "PG", "PG-13"])
        for word, shown in got["shown"].items():
            on = tuple(l for l in ("G", "PG", "PG-13") if vidalign._would_mute((lx.match(word)[2],), lx, l))
            where = got["every"] if len(on) == 3 else says["strong" if len(on) == 2 else "mild"]
            self.assertIn(shown, where.lower(), (word, on))

    def test_times_and_names(self):
        got = run("""out.d = [48, 365, 4320].map(words.duration); out.c = [65, 3725].map(words.clock); out.r = [6000, 7200, 1500].map(words.runtime);
          out.t = words.shortTitle({title: "Drive (2011) {edition-Theatrical} [2160p x].mkv"}); out.u = words.shortTitle({source_name: "Up.mkv"});
          out.s = words.shortTitle({title: "S.W.A.T [2160p x].mkv"});""")
        self.assertEqual(got["d"], ["48s", "6m 05s", "1h 12m"])
        self.assertEqual((got["c"], got["r"]), (["1:05", "1:02:05"], ["1 hr 40 min", "2 hr", "25 min"]))
        self.assertEqual((got["t"], got["u"]), ("Drive (2011), Theatrical", "Up"))
        self.assertEqual(got["s"], "S.W.A.T", "its extension went with the tags")

    def test_a_name_is_found_however_it_is_typed(self):
        got = run("""out.t = ["Les Mis\\u00e9rables (2012)", " MISERABLES", "Ocean\\u2019s Eleven", null].map(words.typed);""")
        self.assertEqual(got["t"], ["les miserables (2012)", "miserables", "ocean's eleven", ""])


class LevelsTests(unittest.TestCase):
    def test_the_page_says_each_level_there_is(self):
        import segmap
        with open(os.path.join(WEB, "words.js"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("LEVELS = %s;" % json.dumps(list(segmap.TIERS)), text)
        for tier in segmap.TIERS:
            self.assertIn('  "%s": "' % tier, text)


class ImportTests(unittest.TestCase):
    def test_every_name_of_another_file_is_imported_where_it_is_used(self):
        """One that is not stops every draw from the moment its line is reached (2026-12-30): the page stands still."""
        files = {}
        for name in os.listdir(WEB):
            if name.endswith(".js"):
                with open(os.path.join(WEB, name), encoding="utf-8") as f:
                    files[name] = re.sub(r"(?m)^\s*//.*$", "", f.read())
        missing = []
        for name, text in files.items():
            body = re.sub(r"(?m)^import .*$", "", text)
            has = set(re.findall(r"\w+", " ".join(re.findall(r"import \{([^}]*)\}", text)))) | set(re.findall(r"(?:const|let|function) (\w+)", body))
            for other, there in files.items():
                for x in set(re.findall(r"(?m)^export (?:async )?(?:const|let|function) (\w+)", there)) - has if other != name else ():
                    if re.search(r"(?<![\w.$\"'`-])%s(?![\w:\"'`-])" % x if x.isupper() else r"(?<![\w.$])%s\(" % x, body):
                        missing.append((name, x, other))
        self.assertEqual(missing, [])


class OneButtonTests(unittest.TestCase):
    def test_a_film_has_its_button_on_its_own_page_and_not_in_the_list(self):
        with open(os.path.join(WEB, "films.js"), encoding="utf-8") as f:
            page = f.read()
        self.assertEqual(page.count("power("), 2, "what it is, and the one place it stands in")
        row = page[page.index("export function filmList("):page.index("export function filmsPage(")]
        self.assertNotIn("power(", row)
        self.assertNotIn("activate", row.lower())


class NameTests(unittest.TestCase):
    def test_the_page_goes_by_its_name_everywhere(self):
        """The tab, a phone's Home Screen (its own two places), the top of the page and every sentence. It had another until
        2026-12-30."""
        for name in sorted(os.listdir(WEB)):
            if not name.endswith(".png"):
                with open(os.path.join(WEB, name), encoding="utf-8") as f:
                    self.assertNotIn("expurgate", f.read().lower(), name)
        with open(os.path.join(WEB, "app.webmanifest"), encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual((m["name"], m["short_name"]), ("LocalAngel", "LocalAngel"))
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("<title>LocalAngel</title>", page)
        self.assertIn('<meta name="apple-mobile-web-app-title" content="LocalAngel">', page)


class IconTests(unittest.TestCase):
    def test_every_icon_is_there_and_asked_for_by_its_newest_address(self):
        """Browsers and home screens keep an icon by its address, so a new drawing gets another word after the ?."""
        named = []
        for name in ("index.html", "app.js", "app.webmanifest"):
            with open(os.path.join(WEB, name), encoding="utf-8") as f:
                named += re.findall(r"/icon-(\d+)\.png([^\"]*)\"", f.read())
        self.assertEqual(sorted(named), [("180", "?halo"), ("192", "?halo"), ("192", "?halo"), ("192", "?halo"), ("512", "?halo")])
        for size in {int(n) for n, _word in named}:
            with open(os.path.join(WEB, "icon-%d.png" % size), "rb") as f:
                head = f.read(26)
            self.assertEqual(struct.unpack(">II", head[16:24]), (size, size))
            self.assertIn(head[25], (2, 3), "no see-through ground: an iPhone would fill it in")

    def test_the_header_draws_no_rim_around_it(self):
        with open(os.path.join(WEB, "app.css"), encoding="utf-8") as f:
            rules = re.findall(r"\.brand img \{([^}]*)\}", f.read())
        self.assertTrue(rules)
        for word in ("outline", "border", "shadow", "background"):
            self.assertNotIn(word, " ".join(rules))


if __name__ == "__main__":
    unittest.main()
