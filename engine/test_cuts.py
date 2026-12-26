#!/usr/bin/python3
"""Tests for engine/cutlist.py — the V3 cut math. All PURE, no ffmpeg. The load-bearing
test is Risk 5 (docs/VIDANGEL.md): remap_spans must SHIFT by the removed frames, and a
test that only checks identity or monotonicity would pass on an implementation that
forgets the shift."""
import unittest

import cutlist

RATE = "24000/1001"


def moments(*decisions):
    """Moment dicts shaped like the pipeline's, each cut-decided at frames 100..200."""
    return [{"decision": d, "start_frame": 100, "end_frame": 200} for d in decisions]


class CutMomentTests(unittest.TestCase):
    def test_cut_moments_filters_decisions(self):
        ms = cutlist.cut_moments(moments("cut", "cut+mask", "mute", "black_box"))
        self.assertEqual([m["decision"] for m in ms], ["cut", "cut+mask"])

    def test_cut_moments_garbage(self):
        self.assertEqual(cutlist.cut_moments(None), [])
        self.assertEqual(cutlist.cut_moments([{}, {"decision": None}]), [])

    def test_removed_spans_merges_and_clamps(self):
        ms = [{"decision": "cut", "start_frame": 50, "end_frame": 150},
              {"decision": "cut+mask", "start_frame": 120, "end_frame": 200},
              {"decision": "cut", "start_frame": -5, "end_frame": 10},
              {"decision": "cut", "start_frame": 300, "end_frame": 300},
              {"decision": "cut", "start_frame": 400, "end_frame": 9000}]
        # -5..10 clamps to 0..10 (separate), 50..200 merges, 300..300 degenerate drops,
        # 400..9000 clamps to 400..1000.
        self.assertEqual(cutlist.removed_spans(ms, 1000),
                         [(0, 10), (50, 200), (400, 1000)])

    def test_removed_spans_empty_is_not_cut_mode(self):
        # Empty is the "nothing decided to cut" signal the caller must read as
        # "not cut mode" — never "cut everything".
        self.assertEqual(cutlist.removed_spans(moments("mute"), 1000), [])
        self.assertEqual(cutlist.removed_spans(None, 1000), [])
        self.assertEqual(cutlist.removed_spans(moments("cut"), 0), [])

    def test_removed_spans_skips_broken_moments(self):
        ms = [{"decision": "cut"},  # no frames at all
              {"decision": "cut", "start_frame": "x", "end_frame": 5},
              {"decision": "cut", "start_frame": 20, "end_frame": 30}]
        self.assertEqual(cutlist.removed_spans(ms, 100), [(20, 30)])


class KeptTests(unittest.TestCase):
    def test_kept_ranges_complement(self):
        self.assertEqual(cutlist.kept_ranges([(100, 200)], 1000),
                         [(0, 100), (200, 1000)])

    def test_kept_ranges_edge_and_full_coverage(self):
        self.assertEqual(cutlist.kept_ranges([(0, 100)], 1000), [(100, 1000)])
        self.assertEqual(cutlist.kept_ranges([(0, 1000)], 1000), [])

    def test_kept_ranges_empty_removed_is_whole_film(self):
        self.assertEqual(cutlist.kept_ranges([], 1000), [(0, 1000)])

    def test_kept_frame_total(self):
        self.assertEqual(cutlist.kept_frame_total(
            cutlist.kept_ranges([(100, 200), (500, 600)], 1000)), 800)
        self.assertEqual(cutlist.kept_frame_total([]), 0)

    def test_cut_offset_counts_kept_frames(self):
        kept = [(0, 100), (150, 1000)]  # removed (100,150)
        self.assertEqual(cutlist.cut_offset(50, kept), 50)
        # A removed frame maps to the collapse boundary, not to a negative position.
        self.assertEqual(cutlist.cut_offset(150, kept), 100)
        # Risk 5 core: everything after the removed span shifts back by its length.
        self.assertEqual(cutlist.cut_offset(200, kept), 150)
        self.assertEqual(cutlist.cut_offset(1000, kept), 950)

    def test_cut_offset_monotone_in_range(self):
        kept = [(0, 100), (150, 200), (250, 300)]
        prev = 0
        for f in range(0, 301):
            v = cutlist.cut_offset(f, kept)
            # Non-decreasing, and it STALLS exactly across the removed stretches
            # (100..150, 200..250) — removed frames have no output frame of their own.
            # Never above the original frame index: cutting only ever pulls back.
            self.assertGreaterEqual(v, prev)
            self.assertLessEqual(v, f)
            prev = v
        self.assertEqual(cutlist.cut_offset(105, kept),
                         cutlist.cut_offset(149, kept), "must stall across removals")


class RemapTests(unittest.TestCase):
    def setUp(self):
        # removed (100,200): kept [(0,100),(200,1000)]
        self.kept = cutlist.kept_ranges([(100, 200)], 1000)

    def test_remap_shifts_by_removed_length(self):
        # RISK 5 (docs/VIDANGEL.md :281-282): a span after the cut must come back
        # SHIFTED. removed (100,200) removes 100 frames, so (300,400) -> (200,300).
        # An implementation that forgets the shift returns (300,400) and fails here.
        self.assertEqual(cutlist.remap_spans([(300, 400)], self.kept, 1000),
                         [(200, 300)])

    def test_remap_span_straddling_removed_shrinks_stays_one_piece(self):
        # (150,350) covers 50 removed frames (150..199): 150 frames in, 150 out —
        # still ONE span, just shorter; removed frames collapse to a point.
        self.assertEqual(cutlist.remap_spans([(150, 350)], self.kept, 1000),
                         [(100, 250)])

    def test_remap_fully_removed_span_vanishes(self):
        self.assertEqual(cutlist.remap_spans([(120, 180)], self.kept, 1000), [])

    def test_remap_clamps_to_film(self):
        self.assertEqual(cutlist.remap_spans([(900, 5000)], self.kept, 1000),
                         [(800, 900)])

    def test_remap_two_removed_regions_one_span(self):
        kept = cutlist.kept_ranges([(100, 150), (200, 250)], 1000)
        self.assertEqual(cutlist.remap_spans([(80, 280)], kept, 1000),
                         [(80, 180)])

    def test_remap_reversed_and_garbage_dropped(self):
        self.assertEqual(cutlist.remap_spans([(400, 300)], self.kept, 1000), [])
        self.assertEqual(cutlist.remap_spans(["x", (300, 400)], self.kept, 1000),
                         [(200, 300)])
        self.assertEqual(cutlist.remap_spans(None, self.kept, 1000), [])
        self.assertEqual(cutlist.remap_spans([(0, 10)], self.kept, 0), [])


class CutPlanTests(unittest.TestCase):
    def test_plan_covers_kept_ranges_all_encode(self):
        kept = cutlist.kept_ranges([(100, 200)], 1000)
        plan = cutlist.cut_plan(kept, [], RATE)
        self.assertEqual(plan, [("encode", 0, 100), ("encode", 200, 1000)])
        # Coverage: contiguous inside each kept range, ORIGINAL coordinates, no gaps.
        self.assertEqual(cutlist.plan_copied_frames(plan), 0)

    def test_plan_relative_cut_frames_never_vanish(self):
        # The pass2._split_encode quirk: absolute cuts past the range end get filtered
        # by segment_boundaries (0 < c < total) and silently vanish. cutlist
        # relative-izes per range first, so a cut INSIDE a later range still segments.
        # seg_seconds=4 at ~24fps -> target 96 frames; the cut at 700 sits 100 frames
        # into range (600,760) and must produce a boundary there. Range total 160 <
        # hard_max 192, so no mid-shot fills: exactly the two entries below.
        plan = cutlist.cut_plan([(600, 760)], [700], RATE, seg_seconds=4)
        self.assertEqual(plan, [("encode", 600, 700), ("encode", 700, 760)])

    def test_plan_empty_kept_no_entries(self):
        self.assertEqual(cutlist.cut_plan([], [5], RATE), [])
        self.assertEqual(cutlist.cut_plan(None, None, RATE), [])


if __name__ == "__main__":
    unittest.main()