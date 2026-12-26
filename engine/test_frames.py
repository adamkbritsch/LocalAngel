"""Tests for frames.py — the single-decode extraction.

Several tests encode MEASURED facts (docs/MEASUREMENTS.md). Those exist to stop a later
"simplification" from silently reintroducing a 3x slowdown or a wrong frame mapping.
"""
import os
import shutil
import tempfile
import unittest

import frames


class TestHdrDetection(unittest.TestCase):
    def test_pq_and_hlg_need_tonemapping(self):
        self.assertTrue(frames.is_hdr("smpte2084"))
        self.assertTrue(frames.is_hdr("arib-std-b67"))

    def test_sdr_does_not(self):
        for t in ("bt709", "bt470bg", "", None):
            self.assertFalse(frames.is_hdr(t))


class TestHwDownloadFormat(unittest.TestCase):
    def test_follows_the_source_bit_depth(self):
        """hwdownload cannot convert — the format must match the surface. Getting it wrong is a
        hard failure that takes the whole extraction with it: live-caught 2026-09-23, an 8-bit
        h264 title produced 0 frames with "Invalid output format p010le for hwframe download"."""
        self.assertEqual(frames.hw_download_format("yuv420p10le"), "p010le")
        self.assertEqual(frames.hw_download_format("yuv422p10le"), "p010le")
        self.assertEqual(frames.hw_download_format("yuv420p"), "nv12")

    def test_unknown_falls_to_the_librarys_dominant_case(self):
        """96% of the library is 10-bit HEVC. Guessing 8-bit on a probe failure would break the
        common case silently; guessing 10-bit fails loudly on the rare 8-bit one instead."""
        self.assertEqual(frames.hw_download_format(None), "p010le")
        self.assertEqual(frames.hw_download_format(""), "p010le")

    def test_the_graph_uses_it_rather_than_a_hardcoded_format(self):
        self.assertIn("format=nv12", frames.build_filter_complex(12, False, pix_fmt="yuv420p"))
        self.assertIn("format=p010le",
                      frames.build_filter_complex(12, True, pix_fmt="yuv420p10le"))

    def test_never_emits_a_format_list(self):
        """MEASURED: `format=p010le|nv12` is worse than the bug it appears to fix — 6 frames from
        an 8-bit source, ZERO from a 10-bit one, exit code 0 either way. It would have silently
        broken every 10-bit title in the library while reporting success."""
        for pf in ("yuv420p", "yuv420p10le"):
            self.assertNotIn("|", frames.build_filter_complex(12, True, pix_fmt=pf))


class TestTonemapChain(unittest.TestCase):
    def test_linearizes_before_tonemapping_and_retags_after(self):
        """tonemap only operates on linear light. A plain scale+format leaves the frame still
        tagged smpte2084/bt2020 and hands the detector washed-out, wrong-hued garbage — which
        shows up as unexplained misses, never as an error."""
        c = frames.tonemap_chain()
        i_lin = c.index("t=linear")
        i_float = c.index("gbrpf32le")
        i_tm = c.index("tonemap=tonemap=")
        i_retag = c.index("zscale=t=bt709")
        self.assertLess(i_lin, i_float)
        self.assertLess(i_float, i_tm)
        self.assertLess(i_tm, i_retag)

    def test_declares_the_source_transfer_and_primaries(self):
        c = frames.tonemap_chain()
        self.assertIn("tin=smpte2084", c)
        self.assertIn("pin=bt2020", c)
        self.assertIn("rin=tv", c)

    def test_ends_in_a_yuv_pixel_format(self):
        self.assertTrue(frames.tonemap_chain().endswith("format=yuv420p"))


class TestFilterComplex(unittest.TestCase):
    def test_tonemaps_once_not_per_branch(self):
        """MEASURED: the tonemap is ~85% of extraction's cost, so doing it twice is the single
        most expensive mistake available here."""
        g = frames.build_filter_complex(12, hdr=True)
        self.assertEqual(g.count("tonemap=tonemap="), 1)

    def test_decimates_the_proxy_and_composes_the_inference_stride(self):
        """`n` is each filter's OWN input counter, so after select mod 2 it counts survivors.
        mod 2 then mod 6 lands on exactly every 12th SOURCE frame — verified end to end."""
        g = frames.build_filter_complex(12, hdr=True, proxy_div=2)
        self.assertIn("mod(n,2)", g)
        self.assertIn("mod(n,6)", g)

    def test_falls_back_to_no_decimation_when_stride_is_not_a_multiple(self):
        """If the composition would not land on every stride-th source frame, do not compose at
        all — a wrong frame mapping is far worse than a slower proxy."""
        g = frames.build_filter_complex(5, hdr=True, proxy_div=2)
        self.assertNotIn("mod(n,2)", g)
        self.assertIn("mod(n,5)", g)

    def test_never_uses_setpts_so_the_proxy_keeps_the_films_timeline(self):
        """A setpts=0.5*PTS halves the proxy's duration, which would make every coverage-strip
        position point at the wrong moment. Verified: proxy 61.73 s against source 61.71 s."""
        self.assertNotIn("setpts", frames.build_filter_complex(12, hdr=True))

    def test_never_uses_the_fps_filter(self):
        """MEASURED: fps=N rewrites the timebase and the source frame index becomes
        unrecoverable. Decimation must be done with select, which preserves it."""
        for hdr in (True, False):
            self.assertNotIn("fps=", frames.build_filter_complex(12, hdr=hdr))

    def test_sdr_source_skips_the_tonemap_entirely(self):
        g = frames.build_filter_complex(12, hdr=False)
        self.assertNotIn("tonemap", g)
        self.assertIn("format=yuv420p", g)

    def test_software_path_uses_plain_scale_not_scale_vt(self):
        g = frames.build_filter_complex(12, hdr=True, hwaccel=False)
        self.assertNotIn("scale_vt", g)
        self.assertNotIn("hwdownload", g)


class TestExtractCommand(unittest.TestCase):
    def test_uses_videotoolbox_vld_not_plain_videotoolbox(self):
        """MEASURED: `videotoolbox` alone fails with a format-negotiation error, and it also
        downloads every frame instead of letting select discard them on the GPU."""
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True)
        self.assertIn("videotoolbox_vld", cmd)

    def test_names_frames_by_pts_with_passthrough_timing(self):
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True)
        self.assertIn("-frame_pts", cmd)
        self.assertIn("passthrough", cmd)

    def test_omits_the_audio_output_entirely_when_there_is_none(self):
        """A `0:a:0?` optional map is NOT enough: with no audio the WAV output has zero streams and
        ffmpeg fails the WHOLE command with 'Output file does not contain any stream'
        (live-caught 2026-09-22 on a video-only DV excerpt)."""
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav",
                                           12, True, with_audio=False)
        self.assertNotIn("/a.wav", cmd)
        self.assertNotIn("pcm_s16le", cmd)

    def test_emits_the_audio_output_when_there_is_audio(self):
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav",
                                           12, True, with_audio=True)
        self.assertIn("/a.wav", cmd)
        self.assertIn("pcm_s16le", cmd)
        self.assertIn(str(frames.ASR_RATE), cmd)

    def test_asr_audio_is_mono(self):
        """Scoped to the WAV output's OWN options.

        Taking the first `-ac` in the command found the PROXY's downmix once the proxy was made
        stereo, so this passed or failed depending on argument order rather than on what the WAV is."""
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True)
        tail = cmd[cmd.index("/a.wav") - 14:cmd.index("/a.wav")]
        self.assertIn("-ac", tail)
        self.assertEqual(tail[tail.index("-ac") + 1], "1")

    def test_the_review_proxy_audio_is_stereo(self):
        """A 6-channel AAC with an unknown layout cannot be re-encoded, and every preview cut from
        the proxy came out 0 bytes because of it."""
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True)
        head = cmd[:cmd.index("/p.mp4")]
        self.assertIn("-ac", head)
        self.assertEqual(head[head.index("-ac") + 1], "2")


class TestFrameIndexing(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _write(self, names):
        for n in names:
            open(os.path.join(self.d, n), "w").close()

    def test_ordinal_rule_is_authoritative_for_pts_as_index(self):
        """Live-caught: the same stride-12 sampling produced filenames 0,12,24 through the split
        graph on an .mkv but 0,12012,24024 through a plain -vf on a .mov. Dividing would have been
        right in one case and 1001x wrong in the other."""
        self._write(["0.jpg", "12.jpg", "24.jpg", "36.jpg"])
        self.assertEqual([f for f, _ in frames.sampled_frames(self.d, 12)], [0, 12, 24, 36])

    def test_ordinal_rule_is_authoritative_for_native_timebase_pts(self):
        self._write(["0.jpg", "12012.jpg", "24024.jpg", "36036.jpg"])
        self.assertEqual([f for f, _ in frames.sampled_frames(self.d, 12)], [0, 12, 24, 36])

    def test_sorts_numerically_not_lexically(self):
        """'1000.jpg' sorts before '999.jpg' as a string, which would scramble every index."""
        self._write(["0.jpg", "12.jpg", "996.jpg", "1008.jpg"])
        self.assertEqual([f for f, _ in frames.sampled_frames(self.d, 12)], [0, 12, 24, 36])

    def test_consistency_accepts_pts_as_index(self):
        self._write(["0.jpg", "12.jpg", "24.jpg"])
        ok, why = frames.sample_consistency(self.d, 12)
        self.assertTrue(ok, why)

    def test_consistency_accepts_native_timebase_pts(self):
        self._write(["0.jpg", "12012.jpg", "24024.jpg"])
        ok, why = frames.sample_consistency(self.d, 12, "24000/1001", "1/24000")
        self.assertTrue(ok, why)

    def test_consistency_rejects_an_unexplainable_numbering(self):
        """Must fail LOUDLY: every detection downstream is anchored to these indices."""
        self._write(["0.jpg", "7.jpg", "93.jpg"])
        ok, _ = frames.sample_consistency(self.d, 12, "24000/1001", "1/24000")
        self.assertFalse(ok)

    def test_a_video_stream_that_starts_one_frame_in_is_accepted(self):
        """Live-caught 2026-10-06 on The Sopranos S01E01: pts 1, 13, 25, 37 at stride 12, refused.
        The container's video starts at 0.0417 s — one frame — so the first decoded frame IS the
        film's first frame and the ordinal rule holds; the names just count from the stream start."""
        self._write(["1.jpg", "13.jpg", "25.jpg", "37.jpg"])
        ok, why = frames.sample_consistency(self.d, 12, "24000/1001", "1/1000", start_time="0.042000")
        self.assertTrue(ok, why)
        self.assertIn("start", why)

    def test_the_same_offset_with_no_stream_start_behind_it_is_refused(self):
        """Then a leading frame was DROPPED by the decode, ordinal k is source frame k*stride+1, and
        every detection in the film would be one frame early. That must stay a refusal."""
        self._write(["1.jpg", "13.jpg", "25.jpg", "37.jpg"])
        self.assertFalse(frames.sample_consistency(self.d, 12, "24000/1001", "1/1000",
                                                   start_time="0.000000")[0])
        self.assertFalse(frames.sample_consistency(self.d, 12, "24000/1001", "1/1000",
                                                   start_time="0.084000")[0],
                         "a start two frames in does not explain names that start at 1")

    def test_consistency_rejects_an_empty_directory(self):
        ok, why = frames.sample_consistency(self.d, 12)
        self.assertFalse(ok)
        self.assertIn("no sampled frames", why)

    def test_missing_directory_is_empty_not_a_crash(self):
        self.assertEqual(frames.sampled_frames("/nope/nope", 12), [])


class TestCropAccumulation(unittest.TestCase):
    def test_takes_the_widest_extent_not_the_last_value(self):
        """MEASURED: one sampled frame reported w=3626 x=214 — a phantom crop from a dark scene —
        with the very next reporting the true w=3840 x=0. A too-TIGHT crop is the dangerous one:
        it shrinks the active picture area and shifts every normalised box."""
        text = "crop=3626:2160:214:0\ncrop=3840:2160:0:0\ncrop=3700:2160:140:0\n"
        self.assertEqual(frames.accumulate_crop(text, 3840, 2160), (3840, 2160, 0, 0))

    def test_detects_a_genuine_letterbox(self):
        text = "crop=3840:1600:0:280\ncrop=3840:1600:0:280\n"
        self.assertEqual(frames.accumulate_crop(text, 3840, 2160), (3840, 1600, 0, 280))

    def test_no_detections_means_the_full_frame(self):
        self.assertEqual(frames.accumulate_crop("", 3840, 2160), (3840, 2160, 0, 0))

    def test_never_exceeds_the_real_frame(self):
        w, h, x, y = frames.accumulate_crop("crop=9999:9999:0:0", 3840, 2160)
        self.assertLessEqual(w, 3840)
        self.assertLessEqual(h, 2160)



class ExpectedSamplesTests(unittest.TestCase):
    """The coverage arithmetic behind Pass 1's one fail-closed gate."""

    def test_exact_multiple(self):
        self.assertEqual(frames.expected_samples(120, 12), 10)   # 0,12,...,108

    def test_not_a_multiple_rounds_up(self):
        self.assertEqual(frames.expected_samples(121, 12), 11)   # ...,120

    def test_one_frame_film(self):
        self.assertEqual(frames.expected_samples(1, 12), 1)

    def test_stride_one(self):
        self.assertEqual(frames.expected_samples(1460, 1), 1460)

    def test_a_real_film(self):
        # 115 minutes at 24000/1001 sampled every 12th frame
        self.assertEqual(frames.expected_samples(165434, 12), 13787)

    def test_degenerate_inputs_are_zero_not_an_exception(self):
        self.assertEqual(frames.expected_samples(0, 12), 0)
        self.assertEqual(frames.expected_samples(-5, 12), 0)
        self.assertEqual(frames.expected_samples(100, 0), 0)

    def test_a_truncated_prefix_would_be_caught(self):
        """The failure this gate exists for: ffmpeg dies after 40 frames and exits 0. Every name is
        still exactly k*stride, so consistency passes — only the COUNT reveals it."""
        self.assertNotEqual(40, frames.expected_samples(12000, 12))


class CutsFrameCountTests(unittest.TestCase):
    """The cuts.txt invariant behind extract's reuse gate (2026-12-26, Saw): metadata=print writes
    one "frame:" line per decoded frame, so a truncated prefix that a size>0 check accepted is
    caught here by counting, the same way expected_samples catches short frames."""

    def _write(self, lines):
        f = tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False)
        f.write(lines)
        f.close()
        self.addCleanup(lambda: os.remove(f.name))
        return f.name

    def test_a_complete_file_counts_every_frame_line(self):
        # one frame: + three lavfi.scd.* per frame, the real cuts.txt shape
        body = (b"frame:12\nlavfi.scd.score=0.1\nlavfi.scd.decision=KEEP\nlavfi.scd.forced=NONE\n"
                b"frame:24\nlavfi.scd.score=0.2\nlavfi.scd.decision=CHANGE\nlavfi.scd.forced=NONE\n")
        self.assertEqual(frames.cuts_frame_count(self._write(body)), 2)

    def test_a_truncated_prefix_counts_only_what_survived(self):
        body = (b"frame:12\nlavfi.scd.score=0.1\n"
                b"frame:24\nlavfi.scd.scor")   # killed mid-line
        self.assertEqual(frames.cuts_frame_count(self._write(body)), 2)

    def test_missing_or_empty_counts_zero_not_raise(self):
        self.assertEqual(frames.cuts_frame_count("/no/such/cuts.txt"), 0)
        self.assertEqual(frames.cuts_frame_count(self._write(b"")), 0)

    def test_lines_that_only_look_like_frame_lines_do_not_count(self):
        self.assertEqual(frames.cuts_frame_count(self._write(b"lavfi.frame:12\n")), 0)



class FilterPathTests(unittest.TestCase):
    """2026-10-06, Drive (2011): a release name's "[2160p ...]" in the scratch path was read as a pad
    label and failed the scan after a 47 GB download."""

    def test_graph_structure_characters_are_escaped(self):
        import frames
        self.assertEqual(frames.filter_path("/s/D (1) [x; y,z]/cuts.txt"),
                         "/s/D (1) \\[x\\; y\\,z\\]/cuts.txt")

    def test_option_separators_are_escaped_twice(self):
        import frames
        self.assertEqual(frames.filter_path("/s/a:b/it's"), "/s/a\\\\:b/it\\\\\\'s")

    def test_the_scan_graph_carries_the_escaped_paths(self):
        import frames
        g = frames.build_filter_complex(2, True, cuts_file="/w/[x]/cuts.txt", crop_file="/w/[x]/crop.txt")
        self.assertIn("file=/w/\\[x\\]/cuts.txt[scdout]", g)
        self.assertIn("file=/w/\\[x\\]/crop.txt[cropout]", g)


if __name__ == "__main__":
    unittest.main()
