"""Tests for frames.py — the single-decode extraction.

Several tests encode MEASURED facts (docs/MEASUREMENTS.md). Those exist to stop a later
"simplification" from silently reintroducing a 3x slowdown or a wrong frame mapping.
"""
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import frames
import probe
import shots
import versions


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
        # The download format only exists on the hardware path, so the path is named (the default
        # is off on Linux, where this failed 2026-12-27).
        self.assertIn("format=nv12", frames.build_filter_complex(12, False, pix_fmt="yuv420p",
                                                                 hwaccel=True))
        self.assertIn("format=p010le",
                      frames.build_filter_complex(12, True, pix_fmt="yuv420p10le", hwaccel=True))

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

    def test_the_proxy_keeps_the_films_timeline_and_begins_at_its_first_picture(self):
        """A setpts=0.5*PTS halves the proxy's duration, which would make every coverage-strip
        position point at the wrong moment. Verified: proxy 61.73 s against source 61.71 s. Its
        start alone is moved, and only the proxy's (test_soundclock, 2026-12-28)."""
        g = frames.build_filter_complex(12, hdr=True)
        self.assertEqual(g.count("setpts"), 1)
        self.assertIn("[p]setpts=PTS-STARTPTS[proxy]", g)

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
        # hwaccel is NAMED: its default is the platform's (off on Linux), and this test is about
        # what the hardware path emits. Left to the default it failed on the Ally (2026-12-27).
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True,
                                           hwaccel=True)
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
        self.assertEqual(cmd[cmd.index("/a.wav") - 4:cmd.index("/a.wav")], ["-map", "[heard1]", "-c:a", "pcm_s16le"])
        folded = cmd[:cmd.index("1:0")]                     # what the loop back that is [heard1] was given
        self.assertEqual(folded[len(folded) - 1 - folded[::-1].index("-ac"):][:2], ["-ac", "1"])

    def test_the_review_proxy_audio_is_stereo(self):
        """A 6-channel AAC with an unknown layout cannot be re-encoded, and every preview cut from
        the proxy came out 0 bytes because of it."""
        cmd = frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True)
        head = cmd[:cmd.index("/p.mp4")]
        self.assertIn("-ac", head)
        self.assertEqual(head[head.index("-ac") + 1], "2")


class ExtractProgressTests(unittest.TestCase):
    """Live-caught 2026-12-27 on the Ally: twenty-two minutes of "Extract frames" with nothing
    on the page to say it was moving."""

    def _cmd(self, **kw):
        return frames.build_extract_command("ffmpeg", "/s.mkv", "/d", "/p.mp4", "/a.wav", 12, True, **kw)

    def test_progress_is_asked_for_on_stdout_before_the_input(self):
        cmd = self._cmd(progress=True)
        i = cmd.index("-progress")
        self.assertEqual(cmd[i + 1], "pipe:1")
        self.assertLess(i, cmd.index("-i"))
        self.assertIn("-nostats", cmd)
        # Errors stay alone on stderr: that is where a failure's reason is read from.
        self.assertEqual(cmd[cmd.index("-v") + 1], "error")

    def test_it_is_the_same_command_without_it(self):
        plain, asked = self._cmd(), self._cmd(progress=True)
        self.assertNotIn("-progress", plain)
        self.assertEqual([a for a in asked if a not in frames.PROGRESS_ARGS],
                         [a for a in plain if a not in frames.PROGRESS_ARGS])

    def test_the_first_output_is_the_sampled_frames(self):
        """ffmpeg's "frame=" counts the first video output; the readout is in sampled frames."""
        cmd = self._cmd(progress=True)
        self.assertEqual([a for f, a in zip(cmd, cmd[1:]) if f == "-map" and not a.startswith("0:a:")][0], "[infer]")

    def test_only_the_picture_count_is_read_from_the_report(self):
        self.assertEqual(frames.progress_frames("frame=5818"), 5818)
        self.assertEqual(frames.progress_frames("frame=   12 "), 12)
        for line in ("fps=108.2", "out_time_us=69816000", "progress=continue", "dup_frames=0",
                     "drop_frames=3", "frame=N/A", "", None):
            self.assertIsNone(frames.progress_frames(line), line)

    def test_the_decode_reports_frames_as_they_are_written_and_keeps_its_reason(self):
        from unittest import mock
        import procs
        seen, calls = [], []

        def run(cmd, timeout=None, abort=None, on_stdout=None, **kw):
            calls.append(cmd)
            for line in ("frame=120", "fps=100", "progress=continue", "frame=240", "progress=end"):
                on_stdout(line)
            return procs.Result(1, "", "boom: no such file\n")
        tmp = tempfile.mkdtemp()
        with mock.patch.object(frames.procs, "run_capture", side_effect=run):
            ok, why = frames.extract("/s.mkv", os.path.join(tmp, "f"), "/p.mp4", "/a.wav", "24000/1001",
                                     True, on_frames=seen.append)
        self.assertEqual(seen, [120, 240])
        self.assertIn("-progress", calls[0])
        self.assertEqual((ok, why), (False, "extract failed: boom: no such file"))

    def test_a_decode_nobody_listens_to_is_run_as_before(self):
        from unittest import mock
        import procs
        calls = []

        def run(cmd, timeout=None, abort=None, on_stdout=None, **kw):
            calls.append((cmd, on_stdout))
            return procs.Result(0, "", "")
        tmp = tempfile.mkdtemp()
        with mock.patch.object(frames.procs, "run_capture", side_effect=run):
            ok, _ = frames.extract("/s.mkv", os.path.join(tmp, "f"), "/p.mp4", "/a.wav", "24000/1001", True)
        self.assertTrue(ok)
        self.assertNotIn("-progress", calls[0][0])
        self.assertIsNone(calls[0][1])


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

    def test_names_nobody_can_turn_into_frames_are_not_called_consistent(self):
        """With a time base ffprobe does not know, no name could be held against the rule, and "all of none
        are right" let the scan go on with every frame number in doubt."""
        self._write(["0.jpg", "7.jpg", "93.jpg"])
        self.assertFalse(frames.sample_consistency(self.d, 12, "24000/1001", "0/0")[0])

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



class TestWindowedExtraction(unittest.TestCase):
    """The lean scan (2026-12-27): sampled frames only inside VidAngel's marked scenes."""

    def test_no_windows_is_the_old_filter_exactly(self):
        self.assertEqual(frames.build_filter_complex(12, True, windows=None),
                         frames.build_filter_complex(12, True))
        self.assertEqual(frames.window_expr(None), "")
        self.assertEqual(frames.window_expr([]), "")

    def test_the_windows_go_into_both_sampling_selects_and_nowhere_else(self):
        fc = frames.build_filter_complex(12, True, detail=True, cuts_file="/t/cuts.txt",
                                         windows=[(24, 59), (120, 240)], detail_windows=[(36, 47)])
        # detail branch: source frame numbers
        self.assertIn("select='not(mod(n,12))*(between(n,36,47))'", fc)
        # inference branch: AFTER the proxy kept every 2nd frame, so n is the source frame / 2
        self.assertIn("select='not(mod(n,6))*(between(n,12,29)+between(n,60,120))'", fc)
        # the proxy and the cut detector still see the whole film
        self.assertIn("[tm]select='not(mod(n,2))',", fc)
        self.assertIn("scdet=threshold=0", fc)

    def test_odd_edges_round_inward_on_a_decimated_branch(self):
        self.assertEqual(frames.window_expr([(25, 59)], 2), "between(n,13,29)")
        self.assertEqual(frames.window_expr([(25, 25)], 2), "")       # no surviving frame in it

    def test_more_windows_than_ffmpeg_nests_still_make_one_select(self):
        """A violent film has more than a hundred marked scenes, and the lean scan puts one
        window per scene into the select. ffmpeg refuses a flat sum past 100 terms."""
        import ffexpr
        wins = [(i * 100, i * 100 + 40) for i in range(250)]
        expr = frames.window_expr(wins)
        self.assertEqual(expr, ffexpr.any_of(["between(n,%d,%d)" % w for w in wins]))
        self.assertEqual(expr.count("between("), 250)
        self.assertNotIn("+".join("between(n,%d,%d)" % w for w in wins[:ffexpr.FLAT + 1]), expr)

    def test_expected_samples_in_windows(self):
        self.assertEqual(frames.expected_samples_in(1000, 12, [(24, 59)]), 3)       # 24 36 48
        self.assertEqual(frames.expected_samples_in(1000, 12, [(0, 0), (25, 35)]), 1)
        self.assertEqual(frames.expected_samples_in(50, 12, [(24, 999)]), 3)        # clamped: 24 36 48
        self.assertEqual(frames.expected_samples_in(1000, 12, [(0, 999)]),
                         frames.expected_samples(1000, 12))
        self.assertEqual(frames.expected_samples_in(0, 12, [(0, 10)]), 0)
        self.assertEqual(frames.expected_samples_in(1000, 12, None), 0)

    def test_the_command_can_leave_the_asr_wav_out(self):
        base = frames.build_extract_command("ffmpeg", "/s.mkv", "/f", "/p.mp4", "/a.wav", 12, False)
        lean = frames.build_extract_command("ffmpeg", "/s.mkv", "/f", "/p.mp4", "/a.wav", 12, False,
                                            asr_audio=False)
        self.assertIn("/a.wav", base)
        self.assertNotIn("/a.wav", lean)
        self.assertIn("aac", lean)                    # the proxy keeps its own sound

    def test_the_audio_only_command_matches_the_single_decode_audio_arguments(self):
        cmd = frames.build_audio_command("ffmpeg", "/s.mkv", "/a.wav", 2)
        self.assertEqual(cmd[-1], "/a.wav.part")
        for arg in ("0:a:2", "[dec:0]aresample=async=1:first_pts=0[heard]", "-copyts", "pcm_s16le", "16000"):
            self.assertIn(arg, cmd)
        self.assertEqual(cmd[-3:-1], ["-f", "wav"])         # .part has no extension to infer from
        base = frames.build_extract_command("ffmpeg", "/s.mkv", "/f", "/p.mp4", "/a.wav", 12, False,
                                            audio_index=2)
        self.assertIn("[dec:1]aresample=async=1:first_pts=0[heard1]", base[base.index("-filter_complex") + 1])

    def test_real_ffmpeg_writes_exactly_the_frames_inside_the_windows(self):
        """Not an argv assertion: `n` inside a select counts frames THAT FILTER saw, which is the
        whole reason the inference windows are halved. Proven on a real decode."""
        import shutil
        import subprocess
        import tempfile
        ff = frames.FFMPEG
        if not (ff and os.path.exists(ff)):
            self.skipTest("no ffmpeg at %s" % ff)
        d = tempfile.mkdtemp()
        try:
            src = os.path.join(d, "src.mkv")
            r = subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i",
                                "testsrc2=size=640x360:rate=24:duration=5", "-c:v", "libx264",
                                "-pix_fmt", "yuv420p", src], capture_output=True)
            if r.returncode != 0:
                self.skipTest("ffmpeg cannot build the test clip")

            def run(tag, **kw):
                fd, dd = os.path.join(d, tag + "_f"), os.path.join(d, tag + "_d")
                os.makedirs(fd)
                os.makedirs(dd)
                cmd = frames.build_extract_command(ff, src, fd, os.path.join(d, tag + ".mp4"),
                                                   os.path.join(d, tag + ".wav"), 12, False,
                                                   hwaccel=False, with_audio=False, pix_fmt="yuv420p",
                                                   detail_dir=dd, **kw)
                r = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])
                key = lambda n: int(n.split(".")[0])
                return sorted(os.listdir(fd), key=key), sorted(os.listdir(dd), key=key)

            full_f, full_d = run("full")
            self.assertEqual(len(full_f), 10)                       # 120 frames, every 12th
            self.assertEqual(full_f, full_d)
            win_f, win_d = run("win", windows=[(24, 59), (96, 107)], detail_windows=[(36, 47)])
            self.assertEqual(win_f, [full_f[2], full_f[3], full_f[4], full_f[8]])   # 24 36 48 96
            self.assertEqual(win_d, [full_f[3]])                                     # 36
            self.assertEqual(len(win_f), frames.expected_samples_in(120, 12, [(24, 59), (96, 107)]))
            # MORE WINDOWS THAN FFMPEG NESTS (ffexpr): 105 one-frame windows written as a flat
            # sum made a select ffmpeg refused to build, so the scan of a film with that many
            # marked scenes would not have started.
            many = [(k, k) for k in range(105)]
            many_f, _many_d = run("many", windows=many)
            self.assertEqual(many_f, full_f[:9])                                     # 0 12 .. 96
            self.assertEqual(len(many_f), frames.expected_samples_in(120, 12, many))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class PiecesTests(unittest.TestCase):
    """The decode of the whole picture is the longest single thing in a scan (22 minutes on the Ally),
    and it was one ffmpeg: a Deactivate or an AI session threw all of it away."""

    RATE = "24000/1001"
    LATE = "0.500"

    def test_the_pieces_cover_the_film_and_begin_where_every_sample_falls(self):
        for total, rate, stride in ((144000, "24000/1001", 12), (18523 * 30, "60/1", 30), (7301, "25/1", 12)):
            spans = frames.piece_spans(total, rate, stride)
            self.assertEqual((spans[0][0], spans[-1][1]), (0, total))
            self.assertEqual([b for _a, b in spans[:-1]], [a for a, _b in spans[1:]])
            for a, _b in spans:
                self.assertEqual((a % stride, a % (frames.PROXY_FRAME_DIVISOR * frames.CROP_SAMPLE_DIVISOR)), (0, 0))
            self.assertGreater(spans[-1][1] - spans[-1][0], (spans[0][1] - spans[0][0]) // 2 - 1)
        self.assertEqual(frames.piece_spans(100, "24/1", 12), [(0, 100)])
        self.assertEqual(frames.piece_spans(0, "24/1", 12), [])

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.src = os.path.join(cls.d, "film.mkv")
        wav = os.path.join(cls.d, "a.wav")
        # Nine seconds, cuts at 40, 96 (where a piece begins) and 150, bars above and below, and a
        # picture that starts half a second into its file.
        draw = ",".join("drawbox=y=40:h=280:c=%s:t=fill:enable='between(n,%d,%d)'" % c for c in
                        (("red", 40, 95), ("white", 96, 149), ("blue", 150, 300)))
        subprocess.check_call([frames.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                               "testsrc2=size=640x360:rate=%s:duration=9" % cls.RATE, "-f", "lavfi", "-i",
                               "sine=d=9.5", "-vf", "drawbox=h=40:c=black:t=fill,drawbox=y=320:h=40:c=black:"
                               "t=fill," + draw, "-c:v", "libx264", "-preset", "ultrafast", "-g", "50",
                               "-pix_fmt", "yuv420p", "-c:a", "flac", os.path.join(cls.d, "0.mkv")])
        subprocess.check_call([frames.FFMPEG, "-v", "error", "-y", "-itsoffset", cls.LATE, "-i",
                               os.path.join(cls.d, "0.mkv"), "-i", os.path.join(cls.d, "0.mkv"), "-map", "0:v",
                               "-map", "1:a", "-c", "copy", "-avoid_negative_ts", "disabled", cls.src])
        subprocess.check_call([frames.FFMPEG, "-v", "error", "-y", "-i", cls.src, "-ac", "1", "-ar", "16000", wav])
        cls.vs = probe.video_stream(probe.probe(cls.src))
        cls.total = probe.packet_frame_count(cls.src)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def paths(self, name):
        out = os.path.join(self.d, name)
        os.makedirs(out, exist_ok=True)
        shutil.copy(os.path.join(self.d, "a.wav"), out)
        return out

    def run_it(self, out, pieces=True, abort=None, on_frames=None, made_from=("film", 1)):
        kw = dict(total_frames=self.total, time_base=self.vs["time_base"], late=self.LATE,
                  pieces_dir=os.path.join(out, "pieces"), made_from=made_from) if pieces else {}
        with mock.patch.object(frames, "PIECE_SECONDS", 2):
            return frames.extract(
                self.src, os.path.join(out, "frames"), os.path.join(out, "proxy.mp4"), os.path.join(out, "a.wav"),
                self.RATE, False, stride=12, hwaccel=False, cuts_file=os.path.join(out, "cuts.txt"),
                crop_file=os.path.join(out, "crop.txt"), pix_fmt="yuv420p", detail_dir=os.path.join(out, "detail"),
                detail_windows=[(36, 60), (150, 180)], asr_audio=False, picture_start=self.vs["start_time"],
                abort=abort, on_frames=on_frames, **kw)

    def made(self, out):
        have = {}
        for sub in ("frames", "detail"):
            for n in os.listdir(os.path.join(out, sub)):
                with open(os.path.join(out, sub, n), "rb") as f:
                    have[sub + "/" + n] = f.read()
        with open(os.path.join(out, "cuts.txt")) as f:
            cuts = shots.parse_cuts(f.read(), self.RATE, self.vs["time_base"], self.vs["start_time"])
        with open(os.path.join(out, "crop.txt")) as f:
            crop = frames.accumulate_crop_metadata(f.read(), 640, 360, 854, 480)
        said = subprocess.run([versions.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                               "packet=pts_time", "-of", "csv=p=0", os.path.join(out, "proxy.mp4")],
                              capture_output=True, text=True).stdout
        times = sorted(float(x.strip(",")) for x in said.split())
        return have, cuts, crop, times

    def asked(self, seen):
        real = frames.procs.run_capture

        def run(cmd, **kw):
            seen.append(cmd)
            return real(cmd, **kw)
        return mock.patch.object(frames.procs, "run_capture", side_effect=run)

    def test_made_in_pieces_it_is_what_one_run_makes(self):
        whole, parts, seen, said = self.paths("whole"), self.paths("parts"), [], []
        self.assertEqual(self.run_it(whole, pieces=False), (True, "extracted"))
        with self.asked(seen):
            self.assertEqual(self.run_it(parts, on_frames=said.append), (True, "extracted"))
        self.assertEqual(len([c for c in seen if self.src in c]), 4)
        a, b = self.made(whole), self.made(parts)
        self.assertEqual(sorted(a[0]), sorted(b[0]))
        self.assertEqual(a[0], b[0])                                  # every picture, byte for byte
        self.assertEqual(a[1], b[1])                                  # every frame's score, the cut at a join too
        self.assertEqual([f for f, s in b[1] if s > 5], [40, 96, 150])
        self.assertEqual(a[2], b[2])
        self.assertEqual(len(a[3]), len(b[3]))
        self.assertLess(max(abs(x - y) for x, y in zip(a[3], b[3])), 0.003)
        self.assertEqual(frames.cuts_frame_count(os.path.join(parts, "cuts.txt")), self.total)
        self.assertEqual(said, sorted(said))
        self.assertEqual(said[-1], frames.expected_samples(self.total, 12))
        self.assertFalse(os.path.exists(os.path.join(parts, "pieces")))
        self.assertEqual([s["codec_type"] for s in probe.probe(os.path.join(parts, "proxy.mp4"))["streams"]],
                         ["video", "audio"])

    def test_a_decode_that_was_stopped_goes_on_with_the_piece_it_was_in(self):
        out, abort, seen, said = self.paths("stopped"), threading.Event(), [], []
        real = frames.procs.run_capture

        def late(cmd, **kw):                # the third takes its time, and is stopped in it
            seen.append(cmd)
            if len(seen) == 3:
                threading.Timer(0.3, abort.set).start()
                cmd = cmd[:cmd.index("-i")] + ["-re"] + cmd[cmd.index("-i"):]
            return real(cmd, **kw)
        with mock.patch.object(frames.procs, "run_capture", side_effect=late):
            self.assertEqual(self.run_it(out, abort=abort), (False, frames.cancel.REASON))
        self.assertEqual(len(seen), 3)
        del seen[:]
        with self.asked(seen):
            self.assertEqual(self.run_it(out, on_frames=said.append), (True, "extracted"))
        self.assertEqual(len([c for c in seen if self.src in c]), 2)
        self.assertGreaterEqual(said[0], 8)                          # what was there is counted from the start
        whole = self.paths("whole2")
        self.run_it(whole, pieces=False)
        self.assertEqual(self.made(whole)[:3], self.made(out)[:3])

    def test_pieces_made_from_something_else_are_not_used(self):
        out, abort, seen = self.paths("other"), threading.Event(), []
        with self.asked(seen):
            self.assertEqual(self.run_it(out, abort=abort, on_frames=lambda n: abort.set()),
                             (False, frames.cancel.REASON))
        self.assertLess(len(seen), 4)
        del seen[:]
        with self.asked(seen):
            self.assertEqual(self.run_it(out, made_from=("film", 2)), (True, "extracted"))
        self.assertEqual(len([c for c in seen if self.src in c]), 4)

    def test_a_film_with_a_per_cent_sign_in_its_name_is_scanned(self):
        """Its folder has the name of its file, and ffmpeg numbers the pictures by a pattern that has the
        folder in it (2026-12-29: "100% Wolf" could not be scanned)."""
        whole = self.paths("whole4")
        self.run_it(whole, pieces=False)
        for pieces in (False, True):
            with self.subTest(pieces=pieces):
                out = self.paths("100% film, 5%d " + str(pieces))
                self.assertEqual(self.run_it(out, pieces=pieces), (True, "extracted"))
                self.assertEqual(self.made(whole)[:3], self.made(out)[:3])

    def test_a_film_a_seek_does_not_land_in_is_decoded_in_one_run(self):
        """Two pictures off in one piece: every count is right, and every picture in it is another."""
        out, seen, real = self.paths("odd"), [], frames.timing.seek_seconds
        with self.asked(seen), mock.patch.object(frames.timing, "seek_seconds", lambda f, r, late=0: real(
                f + 2 if f == 24 else f, r, late)):
            self.assertEqual(self.run_it(out), (True, "extracted"))
        self.assertNotIn("-ss", [c for c in seen if self.src in c][-1])
        whole = self.paths("whole3")
        self.run_it(whole, pieces=False)
        self.assertEqual(self.made(whole)[:3], self.made(out)[:3])
        self.assertFalse(os.path.exists(os.path.join(out, "pieces")))


if __name__ == "__main__":
    unittest.main()
