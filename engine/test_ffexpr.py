import os
import re
import subprocess
import unittest

import ffexpr
import versions


def between(x, lo, hi):
    return 1 if lo <= x <= hi else 0


def value(expr, t):
    """The expression's value at time t: it is plain arithmetic once `between` exists."""
    return eval(expr, {"__builtins__": {}}, {"between": between, "t": t, "n": t})


def longest_chain(expr):
    """The most terms summed at one level of parentheses: what ffmpeg nests one deep each."""
    worst, counts = 0, [1]
    i = 0
    while i < len(expr):
        c = expr[i]
        if expr.startswith("between(", i):
            i = expr.index(")", i)              # a term's own brackets are not a level
        elif c == "(":
            counts.append(1)
        elif c == ")":
            worst = max(worst, counts.pop())
        elif c == "+":
            counts[-1] += 1
        i += 1
    return max(worst, counts[0])


class AnyOfTests(unittest.TestCase):
    def test_a_short_list_is_the_plain_sum(self):
        self.assertEqual(ffexpr.any_of(["a", "b", "c"]), "a+b+c")
        self.assertEqual(ffexpr.any_of(["a"]), "a")

    def test_nothing_is_the_empty_expression(self):
        self.assertEqual(ffexpr.any_of([]), "")
        self.assertEqual(ffexpr.any_of(None), "")

    def test_a_long_list_is_never_chained_past_what_ffmpeg_takes(self):
        terms = ["between(t,%d.000,%d.500)" % (i, i) for i in range(522)]     # Pulp Fiction's words
        expr = ffexpr.any_of(terms)
        self.assertLessEqual(longest_chain(expr), ffexpr.FLAT)
        self.assertEqual(len(re.findall(r"between\(", expr)), 522)            # every one still there
        self.assertLessEqual(ffexpr.depth(len(terms)), ffexpr.FFMPEG_MAX_DEPTH - 20)

    def test_a_long_list_means_what_the_plain_sum_means(self):
        terms = ["between(t,%d,%d.5)" % (i * 2, i * 2) for i in range(300)]
        expr, flat = ffexpr.any_of(terms), "+".join(terms)
        self.assertNotEqual(expr, flat)
        for t in (0, 0.25, 0.75, 1, 2, 199.9, 200.4, 301, 598.5, 598.6, 1000):
            self.assertEqual(value(expr, t), value(flat, t), t)

    def test_order_is_kept(self):
        terms = ["between(t,%d,%d)" % (i, i) for i in range(200)]
        self.assertEqual(re.findall(r"between\(t,(\d+),", ffexpr.any_of(terms)),
                         [str(i) for i in range(200)])


class RealFfmpegTests(unittest.TestCase):
    """THE LIMIT IS FFMPEG'S, so ffmpeg is asked. An argv assertion passed for three months on a
    command ffmpeg refuses (found 2026-12-27)."""

    def _ff(self):
        ff = versions.FFMPEG
        if not (ff and os.path.exists(ff)):
            self.skipTest("no ffmpeg at %s" % ff)
        return ff

    def _volume(self, expr):
        return subprocess.run([self._ff(), "-nostdin", "-hide_banner", "-loglevel", "error",
                               "-f", "lavfi", "-i", "anullsrc=d=0.1",
                               "-af", "volume=enable='%s':volume=0" % expr, "-f", "null", "-"],
                              capture_output=True, text=True)

    def test_the_plain_sum_is_refused_past_a_hundred_terms(self):
        # If this starts passing, ffmpeg lifted its limit and FFMPEG_MAX_DEPTH is history.
        terms = ["between(t,%d.000,%d.500)" % (i, i) for i in range(ffexpr.FFMPEG_MAX_DEPTH + 1)]
        self.assertNotEqual(self._volume("+".join(terms)).returncode, 0)

    def test_two_thousand_windows_are_accepted(self):
        terms = ["between(t,%d.000,%d.500)" % (i, i) for i in range(2000)]
        r = self._volume(ffexpr.any_of(terms))
        self.assertEqual(r.returncode, 0, (r.stderr or "")[-300:])


if __name__ == "__main__":
    unittest.main()
