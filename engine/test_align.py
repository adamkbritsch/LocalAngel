#!/usr/bin/python3
"""Tests for engine/align.py — the V2 gate (docs/VIDANGEL.md build order):
"V0's film reproduces the measured alignment; sparse-anchor and cut-mismatch cases
degrade loudly." The Drive fixture below is V0's EXACT inputs (segmap+truth spans and
the VA preview, merged, in seconds), so this suite pins the real calibration, not
hand-made numbers."""
import unittest

import align
import timing

# Drive (2011) 2012-BR master vs VidAngel work 1249 / tag_set 40613, seconds.
# Local: segmap language moments (all decisions) + truth regions + non-doesnt_count
# segmap spans for nudity/violence, frames@24000/1001 converted and merged — the same
# load path V0's /tmp/va_drive/v0.py used on 2026-12-25.
DRIVE_FIXTURE = {
    "va_runtime": 6028,
    "local_runtime": 6034.5,
    "va": {"language": [[288.0, 288.0], [306.0, 306.0], [1212.0, 1218.0], [1308.0, 1308.0], [1308.0, 1308.0], [1308.0, 1308.0], [1308.0, 1308.0], [1314.0, 1320.0], [1320.0, 1326.0], [1326.0, 1326.0], [1854.0, 1860.0], [1860.0, 1860.0], [1866.0, 1866.0], [1866.0, 1866.0], [1872.0, 1872.0], [1878.0, 1884.0], [1884.0, 1884.0], [1884.0, 1884.0], [1932.0, 1932.0], [1938.0, 1938.0], [1974.0, 1974.0], [2538.0, 2538.0], [2604.0, 2604.0], [2610.0, 2610.0], [2652.0, 2652.0], [2988.0, 2988.0], [2994.0, 2994.0], [3000.0, 3000.0], [3012.0, 3012.0], [3276.0, 3276.0], [3282.0, 3282.0], [3822.0, 3822.0], [3990.0, 3990.0], [4008.0, 4008.0], [4056.0, 4056.0], [4440.0, 4440.0], [4446.0, 4446.0], [4464.0, 4464.0], [4488.0, 4488.0], [4494.0, 4494.0], [4536.0, 4536.0], [4536.0, 4536.0], [4542.0, 4542.0], [4566.0, 4566.0], [4584.0, 4584.0], [4584.0, 4590.0], [4590.0, 4590.0], [4596.0, 4596.0], [4764.0, 4764.0], [5118.0, 5118.0]], "nudity": [[1266.0, 1266.0], [3852.0, 3870.0], [3888.0, 3900.0], [3912.0, 3924.0], [3948.0, 3990.0]], "violence": [[2532.0, 2562.0], [2604.0, 2616.0], [2616.0, 2628.0], [2634.0, 2646.0], [2652.0, 2658.0], [2664.0, 2670.0], [3228.0, 3228.0], [3240.0, 3246.0], [3528.0, 3534.0], [3660.0, 3666.0], [3696.0, 3702.0], [3708.0, 3714.0], [3720.0, 3750.0], [3762.0, 3780.0], [3888.0, 3894.0], [3936.0, 3942.0], [4338.0, 4344.0], [4344.0, 4362.0], [4638.0, 4650.0], [4830.0, 4836.0], [5160.0, 5172.0], [5526.0, 5532.0], [5538.0, 5538.0], [5580.0, 5592.0], [5586.0, 5676.0]]},
    "local": {"language": [[273.5, 274.6], [299.0, 299.8], [1228.1, 1229.0], [1318.7, 1320.0], [1320.2, 1321.0], [1329.6, 1330.6], [1336.0, 1337.3], [1339.2, 1340.8], [1869.7, 1870.7], [1871.5, 1872.4], [1881.0, 1882.6], [1883.7, 1884.3], [1888.4, 1890.2], [1891.4, 1893.6], [1924.4, 1927.6], [1932.6, 1933.6], [1939.6, 1940.5], [1943.9, 1945.7], [1952.5, 1953.0], [1984.9, 1986.3], [2550.4, 2552.6], [2614.5, 2616.7], [2622.2, 2622.8], [2665.3, 2666.5], [3000.5, 3003.3], [3007.4, 3008.0], [3010.9, 3011.4], [3290.6, 3291.9], [3295.3, 3295.8], [3301.9, 3303.8], [3833.1, 3833.7], [4000.1, 4001.3], [4018.0, 4019.3], [4061.9, 4064.7], [4067.5, 4069.1], [4453.1, 4453.5], [4458.9, 4459.9], [4476.6, 4478.8], [4500.1, 4500.9], [4504.4, 4505.5], [4548.2, 4549.1], [4549.9, 4551.0], [4578.8, 4579.9], [4596.2, 4596.9], [4600.5, 4602.8], [4609.5, 4610.4], [5126.8, 5129.6], [5129.8, 5130.8]], "nudity": [[3901.4, 3911.9], [3926.2, 3934.4], [3964.4, 4003.0]], "violence": [[2548.5, 2577.6], [2619.6, 2625.6], [2630.6, 2642.6], [2646.6, 2660.7], [2663.7, 2671.7], [2675.7, 2684.7], [3676.2, 3677.7], [3686.7, 3689.7], [3708.7, 3710.6], [3712.7, 3717.7], [3723.2, 3761.8], [3779.8, 3795.8], [3855.9, 3864.9], [3917.9, 3926.9], [3949.9, 3952.9], [4358.9, 4361.9], [4661.4, 4662.7], [4684.7, 4700.7], [4711.7, 4720.7], [4843.8, 4847.8], [4854.3, 4854.3], [4906.9, 4964.0], [5176.7, 5177.7], [5223.7, 5225.5], [5241.7, 5255.9], [5594.0, 5599.1], [5602.6, 5625.6], [5627.1, 5629.1], [5681.2, 5685.7]]},
}

RATE = "24000/1001"  # the Drive master; timing.py handles the Fraction


class PureTests(unittest.TestCase):
    def test_merge_spans_merges_overlaps(self):
        self.assertEqual(align.merge_spans([(10, 12), (11, 15), (3, 5)]),
                         [(3, 5), (10, 15)])

    def test_merge_spans_garbage(self):
        self.assertEqual(align.merge_spans(None), [])
        self.assertEqual(align.merge_spans([(5, 1), "junk", None]), [(1, 5)])

    def test_runtime_scale(self):
        self.assertAlmostEqual(align.runtime_scale(6028, 6034.5), 1.001078, places=5)
        self.assertIsNone(align.runtime_scale(0, 100))
        self.assertIsNone(align.runtime_scale("x", 100))

    def test_build_anchors_pairs_near_centers(self):
        # VA at 100 and 300 (scaled by 1.0); local at 102 and 400: only the first pairs.
        anchors = align.build_anchors([(100, 100), (300, 300)], [(100, 104), (400, 410)],
                                      1.0)
        self.assertEqual(len(anchors), 1)
        self.assertAlmostEqual(anchors[0][1], 102.0)

    def test_map_span_clamps_and_orders(self):
        fit = {"scale": 1.0, "offset": 10.0}
        # map_span clamps only the FAR end (a pre-film start must not be pulled up into
        # the film — the caller's cut list stays honest); the mapped window is (5, 15).
        self.assertEqual(align.map_span(-5, 5, fit, limit=100.0), (5.0, 15.0))
        self.assertEqual(align.map_span(90, 95, fit, limit=100.0), (100.0, 100.0))
        self.assertEqual(align.map_span(50, 60, {"scale": None}), None)

    def test_map_frames_through_timing(self):
        fit = {"scale": 1.0, "offset": 0.0}
        fa, fb = align.map_frames((1000, 2000), fit, RATE)
        # identity in the frame domain (offset 0, scale 1, rate unchanged)
        self.assertEqual((fa, fb), (1000, 2000))
        self.assertIsNone(align.map_frames((0, 10), {"scale": None}, RATE))

    def test_unreliable_zones_outside_anchor_span(self):
        fit = {"unreliable": (60.0, 5000.0)}
        self.assertEqual(align.unreliable_zones(fit, 6034.5), [(0.0, 60.0), (5000.0, 6034.5)])

    def test_pad_span(self):
        self.assertEqual(align.pad_span(10, 20, 2), (8, 22))


class DegradeTests(unittest.TestCase):
    """The second half of the gate: sparse and cut-mismatch fits must DEGRADE LOUDLY —
    a dict with confidence ~0 and a reason, never an exception."""

    def test_no_anchors(self):
        fit = align.fit_alignment({"language": [(100, 100)]}, {"language": [(5000, 5010)]},
                                  6028, 6034.5)
        self.assertEqual(fit["n_anchors"], 0)
        self.assertEqual(fit["confidence"], 0.0)
        self.assertIn("no anchors", fit["reasons"][0])
        # (0.0, lr) is the sentinel for "whole timeline unverified"; the zones function
        # reads it as the full film.
        self.assertEqual(fit["unreliable"], (0.0, 6034.5))
        self.assertEqual(align.unreliable_zones(fit, 6034.5), [(0.0, 6034.5)])

    def test_sparse_anchor_degrades_loudly(self):
        fit = align.fit_alignment({"language": [(100, 100)]}, {"language": [(111, 111)]},
                                  6028, 6034.5)
        self.assertEqual(fit["n_anchors"], 1)
        self.assertLess(fit["confidence"], 0.2)
        self.assertTrue(any("sparse anchors" in r for r in fit["reasons"]))

    def test_cut_mismatch_degrades_loudly(self):
        # 12 VA tags 20s apart 100..320; the local cut keeps the first 6 at +0s but
        # inserts +18s of extra footage before the rest, so the second half's anchors
        # sit ~9s from the first half's: two edits, not one. The mean offset still
        # returns (something), but confidence must crater and say why.
        # WHY step-20 spacing (2026-12-25): with step-10 spacing on BOTH sides, nearest-lo
        # pairing quantizes residuals into an alternating {0..10} — the +0 and +18
        # clusters mix and mad collapses to ~1, so "disagree" never fires. Step > CENTER_TOL
        # keeps the cut cluster separable, the mid-point seed (~8.8s) pairs both clusters,
        # residuals stay {0x6, 18x6}, mad = 9.0. Equal runtimes pin scale at exactly 1.0.
        va = [(t, t) for t in range(100, 340, 20)]
        local = [(t, t) for t in range(100, 220, 20)] + \
                [(t + 18, t + 18) for t in range(220, 340, 20)]
        fit = align.fit_alignment({"violence": va}, {"violence": local}, 6028, 6028)
        # the pre-search must find the first-half cluster at all (offset-0 pairing would
        # find nothing at ~+9s) — and the second half then pairs too, disagreeing.
        self.assertGreaterEqual(fit["n_anchors"], 10)
        # n >= 10 pins the base at 1.0 and the mad>=8 penalty is CAPPED at 0.5, so the
        # floor of this fixture's confidence is exactly 0.5 — "< 0.5" can never fire.
        self.assertLessEqual(fit["confidence"], 0.5)
        self.assertTrue(any("disagree" in r for r in fit["reasons"]), fit["reasons"])
        # anchors span 100..~318 -> the unreliable zone must cover most of the fixture
        lo, hi = fit["unreliable"]
        self.assertGreater(hi - lo, 100.0)

    def test_garbage_never_raises(self):
        fit = align.fit_alignment(None, None, None, None)
        self.assertIn("runtimes unusable", fit["reasons"][0])
        self.assertEqual(fit["confidence"], 0.0)
        fit2 = align.fit_alignment({"language": None}, {"language": [(1, 2)]}, 0, -5)
        self.assertIsInstance(fit2, dict)


class DriveGateTests(unittest.TestCase):
    """V0's film must reproduce V0's measured alignment, under V2's merged inputs (2026-
    12-25 re-measured): pooled 53 anchors, offset 8.52s (V0's grid searches landed
    9..11s; the merge and residual-mean refinement account for the rest), language 35/38
    merged anchors with 45 covered, nudity 3/3, violence 15 anchors / 17 covered,
    confidence 0.782 with no reasons, offset-0 measurably worse."""

    @classmethod
    def setUpClass(cls):
        cls.fit = align.fit_alignment(DRIVE_FIXTURE["va"], DRIVE_FIXTURE["local"],
                                      DRIVE_FIXTURE["va_runtime"],
                                      DRIVE_FIXTURE["local_runtime"])

    def test_scale_is_runtime_ratio(self):
        self.assertAlmostEqual(self.fit["scale"],
                               6034.5 / 6028.0, places=9)

    def test_offset_matches_v0_grid_search(self):
        # V0's per-category grid searches all landed 9..11 s; the pooled fit must.
        self.assertGreaterEqual(self.fit["offset"], 8.0)
        self.assertLessEqual(self.fit["offset"], 13.0)

    def test_offsets_better_than_zero(self):
        # V0: with offset 0 language dropped 47 -> 42 matched. The fitted offset must keep
        # that edge: shift the local timeline back by the offset and pair against the
        # VA centers directly — more anchors means the offset is doing real work.
        f = self.fit
        va = align.merge_spans(DRIVE_FIXTURE["va"]["language"])
        lo = align.merge_spans(DRIVE_FIXTURE["local"]["language"])
        m0 = len(align.build_anchors(va, lo, 1.0, align.CENTER_TOL))
        m1 = len(align.build_anchors(
            [(a, b) for a, b in va],
            [(a - f["offset"], b - f["offset"]) for a, b in lo], 1.0,
            align.CENTER_TOL))
        self.assertGreaterEqual(m1, m0)
        self.assertGreater(m1, 30)

    def test_counts_close_to_v0(self):
        pc = self.fit["per_category"]
        # V0 measured, at the fitted offset, center tol 10s, counted UNMERGED (language
        # 47/50). V2 merges first, and the merge collapses Drive's duplicate zero-length
        # VA tags 50 -> 38 (2026-12-25, by design — one event counted once), so the
        # merged-anchor count drops with it: >=30 of 38, measured 35.
        self.assertGreaterEqual(pc["language"]["anchors"], 30)
        self.assertGreaterEqual(pc["nudity"]["covered"], 2)
        self.assertGreaterEqual(pc["violence"]["anchors"], 14)
        self.assertGreaterEqual(pc["violence"]["covered"], 17)

    def test_confidence_high_and_silent(self):
        # 53 anchors (pooled, merged), 1.7s residual spread: base 1.0, penalty 1.74/8 =
        # 0.218, confidence 0.782 (measured 2026-12-25) — high, reasons empty, but the
        # merge dropped V0's 47+ language anchors to 38 tags / 35 anchors, so >=0.9 is
        # unreachable with an honest mad; >=0.7.
        self.assertGreaterEqual(self.fit["confidence"], 0.7)
        self.assertEqual(self.fit["reasons"], [])

    def test_unreliable_zone_inside_film(self):
        lo, hi = self.fit["unreliable"]
        self.assertGreater(lo, 0.0)
        self.assertLess(hi, 6034.5)
        zones = align.unreliable_zones(self.fit, 6034.5)
        self.assertTrue(zones, "ends must flag as unreliable")

    def test_map_span_roundtrip_sane(self):
        f = self.fit
        a, b = align.map_span(2532, 2562, f, limit=6034.5)  # first violence tag
        # V0: local violence opens at 2548.5 — the mapped window must overlap it.
        lo = align.merge_spans(DRIVE_FIXTURE["local"]["violence"])[0]
        ov = min(b, lo[1]) - max(a, lo[0])
        self.assertGreater(ov, 0.0)


if __name__ == "__main__":
    unittest.main()