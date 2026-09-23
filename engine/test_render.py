"""Tests for render.py. Several assert the ABSENCE of things — that is the point."""
import unittest

import render
import versions


class TestDolbyVisionSafety(unittest.TestCase):
    def test_ffmpegs_dolbyvision_flag_is_never_used(self):
        """MEASURED 2026-09-23: `-dolbyvision 1` misaligns the RPU by exactly 23 frames — payloads
        attached to the wrong pictures, the first 23 dropped, no standard tool catching it — and
        `-dolbyvision auto`, the DEFAULT, silently emits no DV at all on a P8.1 source. The decode
        command must never carry it, because the whole design is that ffmpeg's libx265 wrapper is
        never in the path."""
        cmd = render.build_seg_decode_command("ffmpeg", "/s.mkv", 1.0, 100, "drawbox@m0=x=1")
        self.assertNotIn("-dolbyvision", cmd)
        self.assertNotIn("libx265", cmd)

    def test_the_encoder_is_the_standalone_x265_taking_y4m(self):
        cmd = render.build_x265_command("x265", "/r.bin", "/o.hevc", 50)
        self.assertEqual(cmd[:4], ["x265", "--y4m", "-", "--output"])

    def test_x265_interleaves_the_rpu_itself(self):
        cmd = render.build_x265_command("x265", "/r.bin", "/o.hevc", 50)
        self.assertIn("--dolby-vision-rpu", cmd)
        self.assertEqual(cmd[cmd.index("--dolby-vision-rpu") + 1], "/r.bin")
        self.assertEqual(cmd[cmd.index("--dolby-vision-profile") + 1], "8.1")

    def test_aud_is_present_because_verification_depends_on_it(self):
        """--aud puts one access-unit delimiter per frame, which is what lets the frame count be a
        packet scan instead of a 30-50 s decode per segment."""
        self.assertIn("--aud", render.build_x265_command("x265", "/r.bin", "/o.hevc", 50))

    def test_vbv_is_a_hard_ceiling_not_a_target(self):
        """x265's native DV mandates VBV, and the cap is a player guard: a VideoToolbox export
        measured 138.9 Mbps 1-second peaks, which is what made the SHIELD stutter."""
        cmd = render.build_x265_command("x265", "/r.bin", "/o.hevc", 50)
        i = cmd.index("--vbv-maxrate")
        self.assertEqual(cmd[i + 1], "50000")
        self.assertEqual(cmd[cmd.index("--vbv-bufsize") + 1], "50000")


class TestSeekAndSlice(unittest.TestCase):
    def test_seek_is_before_the_input(self):
        """Output seeking decodes from frame 0 — 42x more expensive, measured."""
        cmd = render.build_seg_decode_command("ffmpeg", "/s.mkv", 12.5, 100)
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))

    def test_frame_zero_takes_no_seek_at_all(self):
        cmd = render.build_seg_decode_command("ffmpeg", "/s.mkv", None, 100)
        self.assertNotIn("-ss", cmd)

    def test_rpu_slice_keeps_only_the_segment(self):
        self.assertEqual(render.build_rpu_edit_config(100, 200, 1000),
                         {"remove": ["0-99", "200-999"]})

    def test_a_whole_file_slice_removes_nothing(self):
        self.assertEqual(render.build_rpu_edit_config(0, 1000, 1000), {"remove": []})

    def test_the_first_segment_removes_only_the_tail(self):
        self.assertEqual(render.build_rpu_edit_config(0, 200, 1000), {"remove": ["200-999"]})


class TestProfile7(unittest.TestCase):
    def test_mode_2_is_a_global_flag_before_the_subcommand(self):
        """dovi_tool's -m is global; after the subcommand it is silently a different thing."""
        cmd = render.build_rpu_extract_command("dovi_tool", "/s.mkv", "/r.bin", mode=2)
        self.assertEqual(cmd[1], "-m")
        self.assertEqual(cmd[2], "2")
        self.assertLess(cmd.index("-m"), cmd.index("extract-rpu"))

    def test_no_mode_for_an_already_single_layer_source(self):
        cmd = render.build_rpu_extract_command("dovi_tool", "/s.mkv", "/r.bin")
        self.assertNotIn("-m", cmd)


class TestAudio(unittest.TestCase):
    def test_ships_one_eac3_track(self):
        """A mute forces a re-encode and Atmos survives none, so the filtered edition carries one
        E-AC3 track while the untouched original keeps its Atmos (user-dictated)."""
        cmd = render.build_audio_command("ffmpeg", "/s.mkv", 0, [(1.0, 2.0)], "/a.eac3", "24/1")
        self.assertIn("eac3", cmd)
        self.assertIn("-vn", cmd)

    def test_mutes_become_enable_ranges_in_seconds(self):
        cmd = render.build_audio_command("ffmpeg", "/s.mkv", 0, [(1.2, 1.9)], "/a.eac3", "24/1")
        af = cmd[cmd.index("-af") + 1]
        self.assertIn("between(t,1.200,1.900)", af)
        self.assertIn("volume=0", af)

    def test_no_mutes_still_produces_a_valid_filter(self):
        """An empty -af would be a syntax error, not a no-op."""
        cmd = render.build_audio_command("ffmpeg", "/s.mkv", 0, [], "/a.eac3", "24/1")
        self.assertEqual(cmd[cmd.index("-af") + 1], "anull")


class TestMux(unittest.TestCase):
    def test_uses_mkvmerge_not_the_mp4_muxer(self):
        """MEASURED: ffmpeg's mov/mp4 muxer STRIPS the Dolby Vision configuration record on a plain
        stream copy; matroska preserves it. The library is 96.7% MKV anyway."""
        cmd = render.build_mux_command("mkvmerge", "/v.hevc", "/a.eac3", "/out.mkv")
        self.assertEqual(cmd[0], "mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/out.mkv")


class TestEditionName(unittest.TestCase):
    def test_carries_the_tier(self):
        """Without it, two filtered versions of one film are indistinguishable in Plex — and Adam
        can legitimately want both a G and a PG-13 copy."""
        got = render.edition_name("A Film (2019) [2160p].mkv", "PG-13")
        self.assertIn("{edition-Filtered PG-13}", got)
        self.assertTrue(got.endswith(".mkv"))

    def test_never_collides_with_the_original(self):
        src = "A Film (2019).mkv"
        self.assertNotEqual(render.edition_name(src, "G"), src)

    def test_a_missing_extension_defaults_to_mkv(self):
        self.assertTrue(render.edition_name("A Film", "PG").endswith(".mkv"))


if __name__ == "__main__":
    unittest.main()
