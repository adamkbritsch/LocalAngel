"""The sidecars, including the rounding measurement the format's correctness rests on."""

import math
import unittest
from fractions import Fraction

import sidecars


class TimestampTests(unittest.TestCase):
    def test_frame_zero_is_zero_not_negative(self):
        self.assertEqual(sidecars.ass_timestamp(0, "24/1"), "0:00:00.00")
        self.assertEqual(sidecars.ass_timestamp(-5, "24/1"), "0:00:00.00")

    def test_midpoint_of_frame_twelve_at_24fps(self):
        # 11.5 / 24 = 0.479166 -> 0.48
        self.assertEqual(sidecars.ass_timestamp(12, "24/1"), "0:00:00.48")

    def test_hours_roll_over(self):
        self.assertEqual(sidecars.ass_timestamp(24 * 3600 + 24, "24/1"), "1:00:00.98")

    def test_every_timestamp_lands_inside_its_own_frame_at_ntsc(self):
        """The load-bearing property, checked rather than asserted in prose.

        Any time in (pts(k-1), pts(k)] selects frame k. Measured over a 2-hour film: the midpoint is
        correct on all 172,799 frames under both rounding modes, while k/fps rounded to the nearest
        centisecond is wrong on 86,039 of them — half — first failing at frame 3."""
        r = Fraction(24000, 1001)
        bad_mid = bad_naive = 0
        for k in range(1, 6000):          # 4 minutes; the failure appears by frame 3
            lo, hi = Fraction(k - 1, 1) / r, Fraction(k, 1) / r
            mid = Fraction(int(round(float((Fraction(k, 1) - Fraction(1, 2)) / r) * 100)), 100)
            naive = Fraction(int(round(float(Fraction(k, 1) / r) * 100)), 100)
            if not (lo < mid <= hi):
                bad_mid += 1
            if not (lo < naive <= hi):
                bad_naive += 1
        self.assertEqual(bad_mid, 0)
        self.assertGreater(bad_naive, 2000)

    def test_the_helper_agrees_with_the_midpoint_rule(self):
        r = Fraction(24000, 1001)
        for k in (1, 2, 3, 100, 5000):
            want = Fraction(int(round(float((Fraction(k, 1) - Fraction(1, 2)) / r) * 100)), 100)
            got = sidecars.ass_timestamp(k, "24000/1001")
            h, m, rest = got.split(":")
            s, c = rest.split(".")
            have = Fraction(int(h) * 360000 + int(m) * 6000 + int(s) * 100 + int(c), 100)
            self.assertEqual(have, want, "frame %d" % k)


class DrawingTests(unittest.TestCase):
    def test_rectangle_is_closed_and_axis_aligned(self):
        self.assertEqual(sidecars.drawing(10, 20, 30, 40), "m 10 20 l 40 20 40 60 10 60")

    def test_zero_size_still_draws_one_pixel(self):
        # A zero-width path draws nothing, which would look like the mask failed to load.
        self.assertEqual(sidecars.drawing(0, 0, 0, 0), "m 0 0 l 1 0 1 1 0 1")

    def test_blackout_covers_the_whole_coded_frame(self):
        self.assertEqual(sidecars.full_frame_drawing(3840, 2160),
                         "m 0 0 l 3840 0 3840 2160 0 2160")


class EventTests(unittest.TestCase):
    ACTIVE = (3840, 1600, 0, 280)          # 2.40:1 inside a 3840x2160 frame

    def _track(self, **kw):
        t = {"id": "t0", "label": "X", "start_frame": 100, "end_frame": 200,
             "keyframes": [{"frame": 100, "x": 0.25, "y": 0.5, "w": 0.1, "h": 0.2},
                           {"frame": 150, "x": 0.30, "y": 0.5, "w": 0.1, "h": 0.2}],
             "escalated_to_blackout": False}
        t.update(kw)
        return t

    def test_one_event_per_keyframe_interval(self):
        ev = sidecars.events_for_track(self._track(), self.ACTIVE, "24/1", 3840, 2160)
        self.assertEqual([(a, b) for a, b, _t in ev], [(100, 150), (150, 200)])

    def test_boxes_land_on_the_active_area_not_the_bars(self):
        ev = sidecars.events_for_track(self._track(), self.ACTIVE, "24/1", 3840, 2160)
        # y = 0.5 of a 1600-tall picture offset 280 down -> 1080
        self.assertIn("m 960 1080", ev[0][2])

    def test_a_blackout_is_one_full_frame_event(self):
        ev = sidecars.events_for_track(self._track(escalated_to_blackout=True),
                                       self.ACTIVE, "24/1", 3840, 2160)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0][:2], (100, 200))
        self.assertIn("3840 2160", ev[0][2])

    def test_a_track_with_no_keyframes_is_treated_as_a_blackout(self):
        ev = sidecars.events_for_track(self._track(keyframes=[]), self.ACTIVE, "24/1", 3840, 2160)
        self.assertEqual(len(ev), 1)
        self.assertIn("3840 2160", ev[0][2])

    def test_out_of_order_keyframes_are_sorted(self):
        t = self._track()
        t["keyframes"] = list(reversed(t["keyframes"]))
        ev = sidecars.events_for_track(t, self.ACTIVE, "24/1", 3840, 2160)
        self.assertEqual([a for a, _b, _t in ev], [100, 150])


class ScriptTests(unittest.TestCase):
    def test_playres_matches_the_coded_size(self):
        s = sidecars.build_ass([], (3840, 2160, 0, 0), "24/1", 3840, 2160)
        self.assertIn("PlayResX: 3840", s)
        self.assertIn("PlayResY: 2160", s)

    def test_black_is_opaque(self):
        # ASS alpha is INVERTED: AA=00 is opaque. Getting it backwards yields an invisible mask.
        self.assertEqual(sidecars.BLACK, "&H00000000")
        self.assertIn("&H00000000", sidecars.build_ass([], (10, 10, 0, 0), "24/1", 10, 10))

    def test_alignment_is_top_left_so_pos_is_absolute(self):
        s = sidecars.build_ass([], (10, 10, 0, 0), "24/1", 10, 10)
        style = [l for l in s.splitlines() if l.startswith("Style:")][0]
        self.assertEqual(style.split(",")[18], "7")

    def test_events_are_in_playback_order(self):
        tracks = [{"id": "b", "start_frame": 500, "end_frame": 520, "keyframes": [],
                   "escalated_to_blackout": True},
                  {"id": "a", "start_frame": 100, "end_frame": 120, "keyframes": [],
                   "escalated_to_blackout": True}]
        lines = [l for l in sidecars.build_ass(tracks, (10, 10, 0, 0), "24/1", 10, 10).splitlines()
                 if l.startswith("Dialogue:")]
        self.assertEqual(len(lines), 2)
        self.assertLess(lines[0].split(",")[1], lines[1].split(",")[1])

    def test_burn_command_uses_the_ass_filter_not_subtitles(self):
        cmd = sidecars.build_burn_command("ffmpeg", "in.mkv", "m.ass", "out.mp4", frames=48)
        self.assertIn("ass=m.ass", cmd)
        self.assertNotIn("subtitles=m.ass", cmd)
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "48")


class EdlTests(unittest.TestCase):
    def test_mute_rows_are_seconds_and_action_one(self):
        rows = sidecars.build_edl([{"start_frame": 24, "end_frame": 48}], "24/1").strip()
        self.assertEqual(rows, "1.000\t2.000\t1")

    def test_rows_are_sorted_and_empty_spans_dropped(self):
        out = sidecars.build_edl([{"start_frame": 240, "end_frame": 264},
                                  {"start_frame": 10, "end_frame": 10},
                                  {"start_frame": 24, "end_frame": 48}], "24/1")
        starts = [l.split("\t")[0] for l in out.strip().splitlines()]
        self.assertEqual(starts, ["1.000", "10.000"])

    def test_no_mutes_is_an_empty_file_not_a_stray_newline(self):
        self.assertEqual(sidecars.build_edl([], "24/1"), "")



class BurnSeekTests(unittest.TestCase):
    def test_a_seeked_burn_keeps_absolute_timestamps(self):
        """Without -copyts, input -ss rebases output pts to ~0 while the ASS events carry ABSOLUTE
        times — so a burn of a moment at 31:12 showed the film's FIRST moment painted over the
        picture at 31:12, and nothing where the moment under test was. Measured: a track meant for
        frames 12..17 landed on 24..29 when seeked, and exactly on 12..17 with -copyts."""
        cmd = sidecars.build_burn_command("ffmpeg", "in.mkv", "m.ass", "out.mp4", seek=1.5)
        self.assertIn("-copyts", cmd)
        self.assertLess(cmd.index("-copyts"), cmd.index("-ss"))
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))

    def test_an_unseeked_burn_does_not_need_copyts(self):
        cmd = sidecars.build_burn_command("ffmpeg", "in.mkv", "m.ass", "out.mp4")
        self.assertNotIn("-copyts", cmd)
        self.assertNotIn("-ss", cmd)


if __name__ == "__main__":
    unittest.main()
