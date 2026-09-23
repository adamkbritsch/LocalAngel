"""Tests for shots.py. Pure parsing and planning — the one runner is covered end-to-end by hand."""
import unittest
from fractions import Fraction

import shots

NTSC = Fraction(24000, 1001)
TB_MKV = Fraction(1, 1000)

# The exact two-line record ffmpeg emits, captured from a real run on 2026-09-22.
# The exact two-line record ffmpeg emits. Both spellings are accepted: scdet writes
# lavfi.scd.score, the older select-based scan wrote lavfi.scene_score.
REAL_OUTPUT = """frame:0    pts:1001    pts_time:1.001
lavfi.scd.score=1.000000
frame:1    pts:2002    pts_time:2.002
lavfi.scd.score=0.350000
frame:2    pts:3003    pts_time:3.003
lavfi.scd.score=0.150000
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
        text = "frame:0    pts:0    pts_time:0\nlavfi.scd.score=1.000000\n"
        self.assertEqual(shots.parse_cuts(text, NTSC, TB_MKV), [])

    def test_deduplicates_and_sorts(self):
        text = (REAL_OUTPUT + "frame:3    pts:1001    pts_time:1.001\n"
                              "lavfi.scd.score=0.900000\n")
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

    def test_the_threshold_comes_from_the_films_own_distribution(self):
        """MEASURED 2026-09-23, and the reason the fixed constant is gone: on a 4K DV sitcom the
        `select` scene variable never exceeded 0.2678, so Visionary's inherited 0.40 "strong cut"
        value found ZERO cuts and a whole minute collapsed to 3 shots. The scale depends on
        resolution, tonemapping and how much the material moves, so no constant survives contact
        with a second library."""
        bimodal = [(i, 0.05) for i in range(1, 200)] + [(500 + i * 50, 8.5) for i in range(20)]
        t = shots.natural_threshold([sc for _f, sc in bimodal])
        self.assertGreater(t, 0.05)
        self.assertLessEqual(t, 8.5)
        self.assertEqual(len(shots.shot_cuts(bimodal)), 20)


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


class TestNaturalThreshold(unittest.TestCase):
    def test_finds_the_gap_in_a_bimodal_distribution(self):
        """Real footage separates cleanly: on the measured film everything sat below 1.194, then a
        6.047-wide gap, then the cuts from 7.241 to 10.459."""
        scores = [0.03] * 400 + [0.9, 1.1, 1.194] + [7.241, 8.5, 9.6, 10.459]
        self.assertAlmostEqual(shots.natural_threshold(scores), 7.241, places=3)

    def test_falls_back_rather_than_inventing_cuts_in_smooth_material(self):
        """A film of dissolves and pans has no gap. Forcing one would fabricate shot boundaries,
        and a fabricated boundary truncates a real moment."""
        import random
        random.seed(7)
        smooth = [random.uniform(0.0, 1.0) for _ in range(500)]
        t = shots.natural_threshold(smooth)
        self.assertGreater(t, 0.5, "should sit high in the distribution, not mid-range")

    def test_too_few_samples_yields_no_cuts_rather_than_noise(self):
        self.assertEqual(shots.natural_threshold([0.1, 0.2]), float("inf"))
        self.assertEqual(shots.natural_threshold([]), float("inf"))


class TestDedupeCuts(unittest.TestCase):
    def test_collapses_a_flash_into_one_cut(self):
        """A camera flash scores like a cut twice, a frame apart, and would otherwise make a shot
        too short to hold a moment."""
        got = shots.dedupe_cuts([(100, 8.0), (101, 9.5), (400, 8.2)])
        self.assertEqual([f for f, _s in got], [100, 400])
        self.assertEqual(got[0][1], 9.5, "keeps the higher-scoring frame of the pair")

    def test_leaves_genuinely_separated_cuts_alone(self):
        self.assertEqual(len(shots.dedupe_cuts([(100, 8.0), (200, 8.0)])), 2)


class TestSegmentBoundaries(unittest.TestCase):
    def test_every_boundary_is_a_shot_cut(self):
        """THE INVARIANT: segment boundaries are shot cuts, moments live inside shots, therefore no
        moment ever spans a segment boundary and each sendcmd script is self-contained."""
        rate = Fraction(24)
        cut_frames = [7200, 14400, 21600, 28800]
        ends = shots.segment_boundaries(cut_frames, 36000, rate, seg_seconds=300)
        for e in ends[:-1]:
            self.assertIn(e, cut_frames, "segment boundary %d was not a shot cut" % e)

    def test_segments_are_at_least_the_target_length(self):
        rate = Fraction(24)
        cut_frames = list(range(240, 36000, 240))       # a cut every 10 s
        ends = shots.segment_boundaries(cut_frames, 36000, rate, seg_seconds=300)
        prev = 0
        for e in ends:
            if e != ends[-1]:
                self.assertGreaterEqual(e - prev, 7200)
            prev = e

    def test_a_cutless_stretch_is_still_split(self):
        """The only case where a box can straddle a boundary, and why the renderer still emits a
        carry-over state block at each segment start."""
        rate = Fraction(24)
        ends = shots.segment_boundaries([], 72000, rate, seg_seconds=300, max_factor=2.0)
        self.assertGreater(len(ends), 1)
        self.assertEqual(ends[-1], 72000)

    def test_always_covers_the_whole_film(self):
        rate = Fraction(24)
        for total in (100, 7200, 36000, 172800):
            ends = shots.segment_boundaries([7200], total, rate)
            self.assertEqual(ends[-1], total)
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

    def test_scores_every_frame_rather_than_thresholding_during_the_scan(self):
        """scdet with threshold=0 passes every frame through with its score, so re-thresholding
        never re-decodes — which is what lets the threshold be chosen from the distribution."""
        cmd = " ".join(shots.build_detect_command("ffmpeg", "/x.mkv"))
        self.assertIn("scdet=threshold=0", cmd)
        self.assertNotIn("gt(scene", cmd)

    def test_prints_metadata_to_stdout(self):
        self.assertIn("metadata=print:file=-", " ".join(shots.build_detect_command("ffmpeg", "/x.mkv")))


if __name__ == "__main__":
    unittest.main()
