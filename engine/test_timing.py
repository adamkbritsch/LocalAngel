"""Tests for timing.py — the frame/time arithmetic every other module depends on.

Several tests pin values MEASURED on real ffmpeg runs on 2026-09-22 rather than derived ones.
Those are the ones that must never be "simplified" later.
"""
import unittest
from fractions import Fraction

import timing

NTSC = Fraction(24000, 1001)
TB_MKV = Fraction(1, 1000)       # matroska's millisecond timebase
TB_NATIVE = Fraction(1, 24000)   # what the video stream itself uses


class TestParseRate(unittest.TestCase):
    def test_fraction_string(self):
        self.assertEqual(timing.parse_rate("24000/1001"), NTSC)

    def test_zero_denominator_is_none_not_an_exception(self):
        """ffprobe emits '0/0' for an unknown rate; it must not explode three modules away."""
        self.assertIsNone(timing.parse_rate("0/0"))
        self.assertIsNone(timing.parse_rate("24/0"))

    def test_rejects_nonpositive(self):
        self.assertIsNone(timing.parse_rate("0/1"))
        self.assertIsNone(timing.parse_rate(-24))
        self.assertIsNone(timing.parse_rate(None))

    def test_decimal_and_numeric(self):
        self.assertEqual(timing.parse_rate(25), Fraction(25))
        self.assertEqual(timing.parse_rate("23.976"), Fraction("23.976"))


class TestSnapToStandard(unittest.TestCase):
    def test_measured_rate_snaps_to_exact_rational(self):
        """A rate measured from timestamps lands a hair off; snapping restores exactness so the
        downstream integer math stays integer."""
        self.assertEqual(timing.snap_to_standard(Fraction("23.9761")), NTSC)

    def test_a_genuinely_odd_rate_is_left_alone(self):
        """500/21 is the Sharkboy declared-rate lie (Visionary, commit 3e5305d). It must NOT be
        silently snapped to 24000/1001 — the caller needs to SEE the discrepancy."""
        odd = Fraction(500, 21)
        self.assertEqual(timing.snap_to_standard(odd), odd)


class TestPtsToFrame(unittest.TestCase):
    def test_measured_ntsc_cuts(self):
        """MEASURED 2026-09-22 on a clip built to cut at frames 24/48/72/96 at 24000/1001.
        metadata=print emitted pts 1001/2002/3003/4004 on the 1 ms timebase."""
        for pts, want in ((1001, 24), (2002, 48), (3003, 72), (4004, 96)):
            self.assertEqual(timing.pts_to_frame(pts, NTSC, TB_MKV), want)

    def test_native_timebase_sampled_frames(self):
        """MEASURED: select='not(mod(n,12))' with -fps_mode passthrough kept native 1/24000 pts
        0, 12012, 24024, 36036, 48048."""
        for pts, want in ((0, 0), (12012, 12), (24024, 24), (36036, 36), (48048, 48)):
            self.assertEqual(timing.pts_to_frame(pts, NTSC, TB_NATIVE), want)

    def test_wrong_rate_silently_returns_wrong_frames(self):
        """The failure this module exists to prevent. The SAME pts with a 25/1 rate instead of
        24000/1001 gives 48->48 but 1920ms->48 vs 46 — off by two and growing. Pinned so nobody
        'simplifies' the rate validation away."""
        self.assertEqual(timing.pts_to_frame(1920, Fraction(25), TB_MKV), 48)
        self.assertEqual(timing.pts_to_frame(1920, NTSC, TB_MKV), 46)

    def test_start_time_offset_is_subtracted(self):
        self.assertEqual(timing.pts_to_frame(2001, NTSC, TB_MKV, start_time=1.0), 24)

    def test_unusable_rate_is_none(self):
        self.assertIsNone(timing.pts_to_frame(1001, "0/0", TB_MKV))


class TestFrameToPts(unittest.TestCase):
    def test_roundtrips_against_pts_to_frame(self):
        for frame in (0, 1, 24, 1439, 30567):
            pts = timing.frame_to_pts(frame, NTSC, TB_NATIVE)
            self.assertEqual(timing.pts_to_frame(pts, NTSC, TB_NATIVE), frame)

    def test_native_timebase_is_exactly_1001_per_frame(self):
        self.assertEqual(timing.frame_to_pts(12, NTSC, TB_NATIVE), 12012)


class TestMidpointRule(unittest.TestCase):
    def test_midpoint_lands_strictly_between_neighbouring_frames(self):
        """The whole point: T must be > pts(k-1) and <= pts(k) so it can target frame k and
        nothing else. MEASURED — sendcmd applies at the first frame whose pts >= T."""
        rate = Fraction(24)
        for k in (1, 12, 100, 3599):
            t = timing.frame_midpoint_seconds(k, rate)
            prev = float(Fraction(k - 1) / rate)
            here = float(Fraction(k) / rate)
            self.assertGreater(t, prev, "frame %d midpoint collided with the previous frame" % k)
            self.assertLessEqual(t, here)

    def test_floor_rule_would_collide_and_midpoint_does_not(self):
        """At 23.976 the naive floor rule hits ZERO slack every 240 frames (t(n)=n*1001/24 ms
        lands exactly on a tick). Frame 240 is the first such collision."""
        t = timing.frame_midpoint_seconds(240, NTSC)
        exact = float(Fraction(240) / NTSC)
        self.assertLess(t, exact)
        self.assertGreater(t, float(Fraction(239) / NTSC))

    def test_frame_zero_is_zero_not_negative(self):
        self.assertEqual(timing.frame_midpoint_seconds(0, NTSC), 0.0)


class TestSeekSeconds(unittest.TestCase):
    def test_frame_zero_means_no_seek_at_all(self):
        """None, not 0.0 — the caller omits -ss entirely rather than seeking to the start."""
        self.assertIsNone(timing.seek_seconds(0, NTSC))

    def test_matches_visionary_seg_seek_seconds(self):
        """Visionary's dvcap.seg_seek_seconds is (a-0.5)/fps. Same rule, one implementation."""
        self.assertAlmostEqual(timing.seek_seconds(1439, NTSC), (1439 - 0.5) / (24000 / 1001), places=9)


class TestSendcmdSeconds(unittest.TestCase):
    def test_it_subtracts_exactly_what_was_seeked_by(self):
        """`-ss` rebases the SEEK TARGET to 0, not the segment's first frame.

        The seek target is itself a midpoint, half a frame before the first frame, so the whole
        segment sits half a frame later than a naive `midpoint(frame - start)` assumes. Timing a
        command that way aimed it at the PREVIOUS frame's pts, and sendcmd fires at the first frame
        whose pts >= T — one frame early. Measured 2026-09-23 on a real render: a blackout meant for
        frame 738 began at 737 while a box meant for 555 was exactly right, because Matroska's 1 ms
        pts grid happened to round one below T and the other above."""
        got = timing.sendcmd_seconds(1012, NTSC, segment_start_frame=1000)
        want = timing.frame_midpoint_seconds(1012, NTSC) - timing.seek_seconds(1000, NTSC)
        self.assertAlmostEqual(got, want, places=12)

    def test_a_seeked_segment_lands_on_the_frame_boundary_not_the_midpoint(self):
        """With a seek the safe offset window is (-0.5, +0.5] frames and the rule returns 0.0 —
        the centre. Measured: offset -0.5 fired one frame EARLY; -0.25, 0, +0.25, +0.5 were correct;
        +0.75 fired one frame late."""
        fps = 24000 / 1001.0
        got = timing.sendcmd_seconds(738, NTSC, segment_start_frame=720)
        self.assertAlmostEqual(got * fps - 18, 0.0, places=9)

    def test_an_unseeked_segment_keeps_the_half_frame_midpoint(self):
        """With no seek the window is (-1.0, 0.0] and the rule returns -0.5 — again the centre.
        Measured: offset -0.5 and 0.0 correct, +0.25 one frame late."""
        fps = 24000 / 1001.0
        got = timing.sendcmd_seconds(18, NTSC, segment_start_frame=0)
        self.assertAlmostEqual(got * fps - 18, -0.5, places=9)

    def test_both_cases_sit_half_a_frame_from_either_edge_of_their_window(self):
        """This is the property that makes it immune to the millisecond rounding that hid the bug:
        in both cases the chosen timestamp has half a frame of slack on each side."""
        fps = 24000 / 1001.0
        seeked = timing.sendcmd_seconds(738, NTSC, 720) * fps - 18
        plain = timing.sendcmd_seconds(18, NTSC, 0) * fps - 18
        self.assertAlmostEqual(seeked - plain, 0.5, places=9)

    def test_first_frame_of_a_segment_is_zero(self):
        self.assertEqual(timing.sendcmd_seconds(1000, NTSC, segment_start_frame=1000), 0.0)

    def test_a_frame_before_the_segment_clamps_to_zero(self):
        """A box already active when the segment opens needs its state set at t=0, not at a
        negative timestamp that sendcmd would ignore."""
        self.assertEqual(timing.sendcmd_seconds(900, NTSC, segment_start_frame=1000), 0.0)


class TestSampling(unittest.TestCase):
    def test_stride_for_two_fps_at_ntsc_is_twelve(self):
        """MEASURED: the benchmarked extraction used select='not(mod(n,12))'."""
        self.assertEqual(timing.sample_stride(NTSC, 2.0), 12)

    def test_pts_divisor_is_1001_on_the_native_timebase(self):
        """MEASURED: frame index = pts / 1001 exactly, which is what makes -frame_pts 1 filenames
        directly convertible."""
        self.assertEqual(timing.pts_divisor(NTSC, TB_NATIVE), 1001)

    def test_pts_divisor_is_none_when_not_exact(self):
        """On matroska's 1 ms timebase the division is not an integer, so the caller must fall
        back to pts_to_frame rather than dividing and hoping."""
        self.assertIsNone(timing.pts_divisor(NTSC, TB_MKV))

    def test_stride_never_zero(self):
        self.assertEqual(timing.sample_stride(Fraction(24), 100.0), 1)


if __name__ == "__main__":
    unittest.main()
