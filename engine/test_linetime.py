"""A line that takes too long to word costs itself and never the film (linetime.py), and no pattern can take for ever."""
import ast
import os
import re
import shutil
import signal
import tempfile
import time
import unittest
from unittest import mock

try:
    from re import _constants as sre, _parser as sre_parse
except ImportError:         # before Python 3.11
    import sre_constants as sre
    import sre_parse

import captions
import cleartalk
import describe
import everyday
import linetime
import levels
import lineword
import muteword
import plainword
import procs
import sillyword
import spoken
import texttracks
import told
import whodoes

MINE = (told, describe, whodoes, lineword, captions, spoken, cleartalk, sillyword, plainword, everyday, muteword, texttracks, levels)


def patterns(modules=MINE):
    """{pattern: (where, compiled)}: those that stand in a module, and those written into a call of re's."""
    found = {}

    def walk(o, where):
        if isinstance(o, re.Pattern):
            found.setdefault(o.pattern, (where, o))
        elif isinstance(o, (dict, tuple, list)):
            for v in o.values() if isinstance(o, dict) else o:
                walk(v, where)
    for m in modules:
        for name, v in vars(m).items():
            walk(v, "%s.%s" % (m.__name__, name))
        with open(m.__file__) as f:
            calls = [n for n in ast.walk(ast.parse(f.read())) if isinstance(n, ast.Call) and n.args and
                     isinstance(n.func, ast.Attribute) and getattr(n.func.value, "id", "") == "re"]
        for n in calls:
            try:
                text = eval(compile(ast.Expression(n.args[0]), "x", "eval"), dict(vars(m)))  # noqa: S307 - our own source
            except Exception:  # noqa: BLE001 - put together from what only the running function has
                continue
            if isinstance(text, str):
                walk(re.compile(text, re.I), "%s:%d" % (m.__name__, n.lineno))
    return found


def two_ways(pattern):
    """The first group in `pattern` that repeats and of which one text can be read in more than one way: "(\\w+ ?)*" cuts
    a word up anywhere, and tries every cut."""
    many = (sre.MAX_REPEAT, sre.MIN_REPEAT)

    def least(items):
        return items.getwidth()[0]

    def loose(items):
        """Can `items` be nothing but a repeat without an end?"""
        for i, (op, av) in enumerate(items):
            rest = sum(least(items[k:k + 1]) for k in range(len(items)) if k != i)
            if op in many and av[1] == sre.MAXREPEAT and rest == 0 and least(av[2]) > 0:
                return True
            if op is sre.SUBPATTERN and rest == 0 and loose(av[-1]):
                return True
            if op is sre.BRANCH and rest == 0 and any(loose(b) for b in av[1]):
                return True
        return False

    def look(items):
        for op, av in items:
            if op in many:
                if av[1] == sre.MAXREPEAT and loose(av[2]):
                    return True
                if look(av[2]):
                    return True
            elif op is sre.SUBPATTERN and look(av[-1]):
                return True
            elif op is sre.BRANCH and any(look(b) for b in av[1]):
                return True
            elif op in (sre.ASSERT, sre.ASSERT_NOT) and look(av[1]):
                return True
        return False
    return look(sre_parse.parse(pattern))


class PatternTests(unittest.TestCase):
    def test_the_check_knows_a_bad_one(self):
        for bad in (r"(?:\w+ ?)*blade", r"a(?:(?!to|on)\w+ ?)*b", r"(?:(?:\w+)|x)+y", r"(\s*\w+\s*)+!"):
            self.assertTrue(two_ways(bad), bad)
        for good in (r"(?:\w+ )*blade", r"(?:\w+, )+\w+", r"(?: \w+){0,4}? off", r".*\bback\b.*$", r"(?:an? |the )?\w+"):
            self.assertFalse(two_ways(good), good)

    def test_no_pattern_can_be_read_in_every_way(self):
        found = patterns()
        self.assertGreater(len(found), 700)
        self.assertEqual([w for p, (w, _o) in found.items() if two_ways(p)], [])

    def test_no_pattern_takes_for_ever(self):
        """Each on long heaps of common words and of sixty of its own. In the processor's time: a busy machine fails nothing."""
        heaps = [" ".join([h] * 3) + " zzqx" for h in (
            "A man drags an animal with its front feet bound behind", "two men and two women and two boys and", "word, word, word, word,",
            "is seen as a man is seen as", "a" * 40, "his arms and his legs and his feet and his hands")]

        def late(*_a):
            raise AssertionError("takes for ever")
        before = signal.signal(signal.SIGVTALRM, late)
        self.addCleanup(signal.signal, signal.SIGVTALRM, before)
        self.addCleanup(signal.setitimer, signal.ITIMER_VIRTUAL, 0)
        for text, (where, pattern) in patterns().items():
            own = re.findall(r"[a-z]{2,}", re.sub(r"\\[a-zA-Z]", " ", text.lower())) or ["word"]
            with self.subTest(where):
                signal.setitimer(signal.ITIMER_VIRTUAL, 1.0)
                for heap in heaps + [" ".join((own * 60)[:60]) + " zzqx"]:
                    pattern.search(heap)
                signal.setitimer(signal.ITIMER_VIRTUAL, 0)


class LeftOutTests(unittest.TestCase):
    JOBS = [{"text": "A cook drops a pan.", "reasons": ["graphic violence"], "tier": "G", "theirs": True},
            {"text": "slow", "reasons": [], "tier": "G"}, {"text": "broken", "reasons": [], "tier": "G"},
            {"text": "Two cooks wave.", "reasons": [], "tier": "PG"}]

    def test_only_the_slow_and_the_broken_are_left_out(self):
        did = []

        def word(job, _banned):
            if job["text"] == "slow":
                while True:
                    pass
            if job["text"] == "broken":
                raise IndexError("list index out of range")
            did.append(job["text"])
        start = time.process_time()
        self.assertEqual(linetime.slow(self.JOBS, limit=0.1, word=word), [1, 2])
        self.assertLess(time.process_time() - start, 2)
        self.assertEqual(did, ["A cook drops a pan.", "Two cooks wave."])
        self.assertEqual(signal.getitimer(signal.ITIMER_VIRTUAL)[0], 0)

    def test_a_line_with_the_word_is_asked_as_an_edition_that_mutes_it_words_it_too(self):
        """Exact wording is a setting, and then the line goes PG's way as well."""
        ways = []
        with mock.patch.object(describe, "clean", lambda text, reasons, banned, tier=None: (ways.append(banned("sex")), (None, ""))[1]):
            for text, tier in (("They have sex.", "PG-13"), ("They have sex.", "PG"), ("They fight.", "PG-13")):
                linetime.word({"text": text, "reasons": [], "tier": tier}, lambda w: w == "sex")
        self.assertEqual(ways, [True, describe.MUTED, True, True])

    def test_a_pattern_at_work_is_stopped_too(self):
        """It holds the whole process: only a signal in the main thread gets through to it."""
        bad = re.compile(r"(?:\w+ ?)*blade$")
        self.assertEqual(linetime.slow(self.JOBS[:1], limit=0.1, word=lambda j, _b: bad.search("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa !")), [0])

    def test_the_helper_itself_words_real_lines(self):
        self.assertEqual(linetime.left_out([self.JOBS[0], self.JOBS[3], self.JOBS[0]]), (set(), ""))

    def test_it_is_never_a_gate(self):
        for run in (mock.Mock(side_effect=OSError("no python")), mock.Mock(return_value=procs.Result(1, "", "Traceback\nKeyError: 'x'\n")),
                    mock.Mock(return_value=procs.Result(0, "nonsense", ""))):
            found, why = linetime.left_out(self.JOBS, run=run)
            self.assertEqual(found, set())
            self.assertTrue(why)
            self.assertFalse(os.path.exists(run.call_args[0][0][2]))
        never = mock.Mock()
        self.assertEqual(linetime.left_out([], run=never), (set(), ""))
        never.assert_not_called()

    def test_an_answer_of_the_models_is_left_out_and_stays_on_the_disk(self):
        tracks = [{"id": "m1", "start_frame": 0, "end_frame": 480}]
        moments = [{"id": "m1", "category": "violence", "label": "Graphic Violence", "start_frame": 0, "end_frame": 480, "decision": "blackout"}]
        for tier in ("PG", "G"):
            spans = describe.plan(tracks, moments, None, "24/1", tier=tier)
            self.assertGreater(len(spans), 1)
            said = dict((describe.answer_key(s, tier), t) for s, t in zip(spans, ["A cook opens a door.", "A guard rides a horse."] * 9))
            asked = []

            def too_slow(jobs):
                asked.extend(j["text"] for j in jobs)
                return {"A cook opens a door."}
            work = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, work, True)
            with mock.patch.object(describe, "load_answers", return_value=said):
                out, info = describe.ensure(tracks, moments, None, "24/1", None, work, tier=tier, model_dir=work + "/none", too_slow=too_slow)
                every, _info = describe.ensure(tracks, moments, None, "24/1", None, work, tier=tier, model_dir=work + "/none")
            self.assertEqual(set(n["text"] for n in out), {"A guard rides a horse."})
            self.assertEqual(set(n["text"] for n in every), {"A cook opens a door.", "A guard rides a horse."})
            self.assertGreaterEqual(info["dropped"][describe.TOO_SLOW], 1)
            self.assertIn("A guard rides a horse.", asked)
            self.assertIn("A cook opens a door.", said.values())

    def test_what_it_finds_is_named_by_its_text(self):
        run = mock.Mock(return_value=procs.Result(0, "[1]", ""))
        self.assertEqual(linetime.left_out(self.JOBS, run=run)[0], {"slow"})
