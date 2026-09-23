"""Tests for shots.py. Pure parsing and planning — the one runner is covered end-to-end by hand."""
import unittest
from fractions import Fraction

import shots

NTSC = Fraction(24000, 1001)
TB_MKV = Fraction(1, 1000)

# The exact two-line record ffmpeg emits, captured from a real run on 2026-09-22.
REAL_OUTPUT = """frame:0    pts:1001    pts_time:1.001
lavfi.scene_score=1.000000
frame:1    pts:2002    pts_time:2.002
lavfi.scene_score=0.350000
frame:2    pts:3003    pts_time:3.003
lavfi.scene_score=0.150000
"""


class TestParseCuts(unittest.TestCase):
    def test_parses_real_ffmpeg_output_to_exact_frames(self):
        self.assertEqual(shots.parse_cuts(REAL_OUTPUT, NTSC, TB_MKV),
                         [(24, 1.0), (48, 0.35), (72, 0.15)])

    def test_ignores_the_frame_field_which_is_the_OUTPUT_index(self):
        """`frame:` after a select filter counts SELECTED frames (0,1,2...), not source frames.
        Reading it instead of pts is the classic mistake; this pins that we do not."""
        cuts = shots.parse_cuts(REAL_OUTPUT, NTSC, TB_MKV)
        self.assertNotIn(0, [f for f, _ in cuts])
        self.assertNotIn(1, [f for f, _ in cuts])

    def test_frame_zero_is_dropped(self):
        """A 'cut' at frame 0 is not a cut, it is the start of the film."""
        text = "frame:0    pts:0    pts_time:0\nlavfi.scene_score=1.000000\n"
        self.assertEqual(shots.parse_cuts(text, NTSC, TB_MKV), [])

    def test_deduplicates_and_sorts(self):
        text = (REAL_OUTPUT + "frame:3    pts:1001    pts_time:1.001\n"
                              "lavfi.scene_score=0.900000\n")
        frames = [f for f, _ in shots.parse_cuts(text, NTSC, TB_MKV)]
        self.assertEqual(frames, sorted(set(frames)))

    def test_a_record_without_a_score_is_discarded(self):
        """Truncated output must not produce a cut with a garbage score."""
        self.assertEqual(shots.parse_cuts("frame:0    pts:1001    pts_time:1.001\n", NTSC, TB_MKV), [])

    def test_empty_and_none_are_safe(self):
        self.assertEqual(shots.parse_cuts("", NTSC, TB_MKV), [])
        self.assertEqual(shots.parse_cuts(None, NTSC, TB_MKV), [])


class TestRethresholding(unittest.TestCase):
    def test_one_scan_serves_both_consumers(self):
        """The design: detect once at a low threshold, re-derive both views for free. Changing a
        threshold must never re-run inference."""
        cuts = shots.parse_cuts(REAL_OUTPUT, NTSC, TB_MKV)
        self.assertEqual(shots.cuts_at(cuts, 0.25), [24, 48])
        self.assertEqual(shots.cuts_at(cuts, 0.40), [24])
        self.assertEqual(shots.cuts_at(cuts, 0.10), [24, 48, 72])

    def test_shot_threshold_is_lower_than_strong(self):
        """Recall for shots, precision for segments. If these ever invert, masks bleed across cuts."""
        self.assertLess(shots.SHOT_THRESHOLD, shots.STRONG_THRESHOLD)
        self.assertLessEqual(shots.DETECT_THRESHOLD, shots.SHOT_THRESHOLD)


class TestShotsFromCuts(unittest.TestCase):
    def test_covers_the_whole_film_contiguously(self):
        got = shots.shots_from_cuts([24, 48, 72, 96], 120)
        self.assertEqual(got, [(0, 24), (24, 48), (48, 72), (72, 96), (96, 120)])
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[-1][1], 120)
        for (a, b), (c, _d) in zip(got, got[1:]):
            self.assertEqual(b, c, "shot ranges must be contiguous with no gap or overlap")

    def test_cuts_at_or_past_the_end_are_dropped(self):
        self.assertEqual(shots.shots_from_cuts([24, 120, 500], 120), [(0, 24), (24, 120)])

    def test_no_cuts_is_one_shot(self):
        self.assertEqual(shots.shots_from_cuts([], 120), [(0, 120)])

    def test_never_emits_an_empty_or_inverted_range(self):
        for (a, b) in shots.shots_from_cuts([1, 1, 2, 2, 119], 120):
            self.assertLess(a, b)


class TestShotIndex(unittest.TestCase):
    def test_finds_the_containing_shot(self):
        s = shots.shots_from_cuts([24, 48, 72, 96], 120)
        self.assertEqual(shots.shot_index_for_frame(s, 0), 0)
        self.assertEqual(shots.shot_index_for_frame(s, 23), 0)
        self.assertEqual(shots.shot_index_for_frame(s, 24), 1)
        self.assertEqual(shots.shot_index_for_frame(s, 50), 2)
        self.assertEqual(shots.shot_index_for_frame(s, 119), 4)

    def test_out_of_range_is_none(self):
        s = shots.shots_from_cuts([24], 120)
        self.assertIsNone(shots.shot_index_for_frame(s, 120))
        self.assertIsNone(shots.shot_index_for_frame(s, -1))


class TestSegmentBoundaries(unittest.TestCase):
    def test_every_boundary_is_a_strong_cut(self):
        """THE INVARIANT: segment boundaries are shot cuts, moments live inside shots, therefore
        no moment ever spans a segment boundary."""
        rate = Fraction(24)
        strong = [7200, 14400, 21600, 28800]           # every 300 s
        cuts = [(f, 0.9) for f in strong] + [(f, 0.3) for f in (100, 200, 9000)]
        ends = shots.segment_boundaries(cuts, 36000, rate, seg_seconds=300)
        for e in ends[:-1]:
            self.assertIn(e, strong, "segment boundary %d was not a strong cut" % e)

    def test_weak_cuts_are_not_used_as_segment_boundaries(self):
        rate = Fraction(24)
        cuts = [(7200, 0.30)]                           # below STRONG_THRESHOLD
        ends = shots.segment_boundaries(cuts, 14400, rate, seg_seconds=300)
        self.assertNotIn(7200, ends)

    def test_segments_are_at_least_the_target_length(self):
        """A cut every few seconds must not produce hundreds of tiny segments."""
        rate = Fraction(24)
        cuts = [(f, 0.9) for f in range(240, 36000, 240)]   # a strong cut every 10 s
        ends = shots.segment_boundaries(cuts, 36000, rate, seg_seconds=300)
        prev = 0
        for e in ends:
            if e != ends[-1]:
                self.assertGreaterEqual(e - prev, 7200)
            prev = e

    def test_a_shot_longer_than_the_ceiling_is_split_mid_shot(self):
        """The only case where a box can straddle a boundary, which is why the renderer still
        emits a carry-over state block at each segment start."""
        rate = Fraction(24)
        ends = shots.segment_boundaries([], 72000, rate, seg_seconds=300, max_factor=2.0)
        self.assertGreater(len(ends), 1, "a 50-minute cutless stretch must still be split")
        self.assertEqual(ends[-1], 72000)

    def test_always_covers_the_whole_film(self):
        rate = Fraction(24)
        for total in (100, 7200, 36000, 172800):
            ends = shots.segment_boundaries([(7200, 0.9)], total, rate)
            self.assertEqual(ends[-1], total, "segments must cover through the last frame")
            self.assertTrue(all(0 < e <= total for e in ends))

    def test_unusable_rate_is_empty_not_a_crash(self):
        self.assertEqual(shots.segment_boundaries([], 1000, "0/0"), [])


class TestDetectCommand(unittest.TestCase):
    def test_is_decode_only_and_drops_non_video(self):
        cmd = shots.build_detect_command("ffmpeg", "/x.mkv", 0.1)
        self.assertIn("-an", cmd)
        self.assertIn("-f", cmd)
        self.assertEqual(cmd[-1], "-")
        self.assertIn("null", cmd)

    def test_threshold_reaches_the_filter(self):
        cmd = shots.build_detect_command("ffmpeg", "/x.mkv", 0.42)
        self.assertIn("gt(scene,0.42)", " ".join(cmd))

    def test_prints_metadata_to_stdout(self):
        self.assertIn("metadata=print:file=-", " ".join(shots.build_detect_command("ffmpeg", "/x.mkv")))


if __name__ == "__main__":
    unittest.main()
