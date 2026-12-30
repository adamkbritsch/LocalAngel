"""Tests for render.py. Several assert the ABSENCE of things — that is the point."""
import os
import tempfile
import threading
import unittest

import cancel
import render
import versions


class TestDolbyVisionSafety(unittest.TestCase):
    def test_ffmpegs_dolbyvision_flag_is_never_used(self):
        """MEASURED 2026-09-23: `-dolbyvision 1` misaligns the RPU by exactly 23 frames — payloads
        attached to the wrong pictures, the first 23 dropped, no standard tool catching it — and
        `-dolbyvision auto`, the DEFAULT, silently emits no DV at all on a P8.1 source. The decode
        command must never carry it, because the whole design is that ffmpeg's libx265 wrapper is
        never in the path."""
        cmd = render.build_seg_decode_command("ffmpeg", "/s.mkv", 1.0, 100)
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

    def test_the_decode_hands_on_each_frame_once_and_keeps_no_clock(self):
        """Live-caught 2026-12-28 on Drive: y4m is a constant-rate format, so ffmpeg kept a
        clock for it and REPEATED a frame to stay on it (3 of the film's 20 re-encoded
        stretches). Every frame after the repeat sat one frame number late, so the last frame
        of a hidden shot played after its black screen. The pipe counts frames; ffmpeg must
        pass them through and count nothing."""
        cmd = render.build_seg_decode_command("ffmpeg", "/s.mkv", 12.5, 100)
        self.assertIn("-fps_mode", cmd)
        self.assertEqual(cmd[cmd.index("-fps_mode") + 1], "passthrough")
        self.assertGreater(cmd.index("-fps_mode"), cmd.index("-i"))
        self.assertNotIn("-r", cmd)
        self.assertNotIn("-vsync", cmd)

    def test_the_decode_reports_what_it_did_with_the_frames(self):
        """-stats is what read_decode_log reads the proof from; at -loglevel error ffmpeg says
        nothing about a repeated frame without it."""
        cmd = render.build_seg_decode_command("ffmpeg", "/s.mkv", 12.5, 100)
        self.assertIn("-stats", cmd)
        self.assertLess(cmd.index("-stats"), cmd.index("-i"))


class TestDecodeLog(unittest.TestCase):
    # ffmpeg 9.0.2 on the Ally, Drive's stretch 77605-77820, 2026-12-28.
    REPEATED = ("frame=  213 fps= 71 q=-0.0 size= 5151601KiB time=N/A bitrate=N/A dup=1 drop=0 "
                "speed=N/A elapsed=0:00:03.00    \rframe=  215 fps= 70 q=-0.0 Lsize= 5224501KiB "
                "time=00:00:08.96 bitrate=4772802.6kbits/s dup=1 drop=0 speed=2.93x "
                "elapsed=0:00:03.05    \n")
    CLEAN = ("frame=  120 fps=0.0 q=-0.0 size=  2987520KiB time=N/A bitrate=N/A speed=N/A    \r"
             "frame=  217 fps= 68 q=-0.0 Lsize= 5273101KiB time=00:00:09.05 "
             "bitrate=4772802.6kbits/s speed=2.85x elapsed=0:00:03.17    \n")

    def test_a_repeated_frame_is_read_from_the_last_line(self):
        self.assertEqual(render.read_decode_log(self.REPEATED), ("", 1, 0))

    def test_a_clean_decode_reads_as_nothing_added_and_nothing_lost(self):
        self.assertEqual(render.read_decode_log(self.CLEAN), ("", 0, 0))
        self.assertEqual(render.read_decode_log(""), ("", 0, 0))
        self.assertEqual(render.read_decode_log(None), ("", 0, 0))

    def test_a_dropped_frame_is_read_too(self):
        line = "frame=  100 fps= 50 q=-0.0 Lsize= 10KiB time=00:00:04.17 dup=0 drop=2 speed=2x\n"
        self.assertEqual(render.read_decode_log(line), ("", 0, 2))

    def test_what_ffmpeg_complained_of_is_kept_apart_from_its_progress(self):
        """The reason a decode failed must not read "frame= 213 fps= 71 ..."."""
        text = "[matroska @ 0x1] Could not find codec parameters\n" + self.REPEATED + \
               "/s.mkv: Invalid data found when processing input\n"
        errors, dup, drop = render.read_decode_log(text)
        self.assertEqual(errors, "[matroska @ 0x1] Could not find codec parameters\n"
                                 "/s.mkv: Invalid data found when processing input")
        self.assertEqual((dup, drop), (1, 0))

    def test_a_decode_that_added_or_lost_a_frame_is_refused_with_the_count(self):
        self.assertIsNone(render.decode_frames_verdict(0, 0))
        why = render.decode_frames_verdict(1, 0)
        self.assertIn("repeated 1", why)
        self.assertIn("frame number", why)
        self.assertIn("dropped 2", render.decode_frames_verdict(0, 2))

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

    def test_metadata_goes_behind_its_picture_however_the_stream_is_cut(self):
        """probe.strays: "picture, the next one's headers, the first one's metadata"."""
        nal = lambda kind, body: b"\0\0\0\1" + bytes([kind << 1, 1]) + body
        sets = nal(32, b"v") + nal(33, b"sps") + nal(34, b"p")
        p1, p2, p3 = [nal(k, b"\x80picture%d" % i) for i, k in enumerate((20, 1, 20))]
        m1, m2, m3 = [nal(62, b"entry%d" % i) for i in range(3)]
        good = sets + p1 + m1 + p2 + m2 + sets + nal(39, b"sei") + p3 + m3
        self.assertEqual(b"".join(render.tidied([good])), good)
        for stray, want in ((sets + p1 + m1 + p2 + sets + m2 + sets + p3 + m3, sets + p1 + m1 + p2 + m2 + sets + sets + p3 + m3),
                            (sets + p1 + sets + m1, sets + p1 + m1 + sets)):
            for size in range(1, len(stray) + 1):
                got = b"".join(render.tidied(stray[i:i + size] for i in range(0, len(stray), size)))
                # a zero in front of a start code goes with what stands before it
                self.assertEqual(*[[x.rstrip(b"\0") for x in y.split(b"\0\0\1")] for y in (got, want)], size)
                self.assertEqual(sorted(got), sorted(stray), "nothing added, nothing left out")

    def test_metadata_that_cannot_be_read_out_says_why(self):
        with tempfile.TemporaryDirectory() as d:
            junk, out = os.path.join(d, "junk.mp4"), os.path.join(d, "r.bin")
            with open(junk, "wb") as f:
                f.write(b"not a film" * 100)
            ok, why = render.extract_rpu(junk, out)
            self.assertFalse(ok)
            self.assertIn("junk.mp4", why)
            stopped = threading.Event()
            stopped.set()
            self.assertEqual(render.extract_rpu(junk, out, abort=stopped), (False, cancel.REASON))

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


class TestAudioOnRealFfmpeg(unittest.TestCase):
    """The audio command, RUN. Every other test here reads the argv, and the argv looked right
    for three months while ffmpeg refused it: a film with more than a hundred muted words built
    one expression a hundred-odd deep, and the stage failed after the encode (found 2026-12-27
    on a synthetic track, before any film reached it)."""

    def setUp(self):
        import shutil
        import subprocess
        import tempfile
        self.ff = versions.FFMPEG
        if not (self.ff and os.path.exists(self.ff)):
            self.skipTest("no ffmpeg at %s" % self.ff)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.src = os.path.join(self.d, "src.mkv")
        # A tone in every speaker, so a speaker that should be playing reads loud and a leak shows.
        ins, n = [], 6
        for i in range(n):
            ins += ["-f", "lavfi", "-i", "sine=frequency=%d:sample_rate=48000:duration=30"
                    % (220 * (i + 1))]
        fc = "".join("[%d:a]" % i for i in range(n)) + \
            "amerge=inputs=%d,aformat=channel_layouts=5.1[a]" % n
        r = subprocess.run([self.ff, "-nostdin", "-v", "error", "-y"] + ins +
                           ["-filter_complex", fc, "-map", "[a]", "-c:a", "ac3", "-b:a", "640k",
                            self.src], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("ffmpeg cannot build the test track")

    def _level(self, path, channel, start, dur):
        import subprocess
        import channels
        r = subprocess.run(channels.build_probe_command(self.ff, path, 0, channel, start, dur),
                           capture_output=True, text=True)
        return channels.parse_rms_db(r.stderr)

    def test_a_film_with_550_muted_words_gets_its_track_and_every_mute_lands(self):
        import subprocess
        words = [(1 + i * 0.05, 1 + i * 0.05 + 0.02) for i in range(549)] + [(29.0, 29.6)]
        full = [(20.0, 22.0)]
        out = os.path.join(self.d, "a.eac3")
        cmd = render.build_audio_command(self.ff, self.src, 0, words, out, "24000/1001",
                                         layout="5.1(side)", channel_mutes={"FC": list(words)},
                                         source_channels=6, full_mutes=full)
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stderr or "")[-400:])
        fc, fl = 2, 0
        # the last word of the 550: the dialogue speaker is silent, the music is not
        self.assertLess(self._level(out, fc, 29.1, 0.4), -80)
        self.assertGreater(self._level(out, fl, 29.1, 0.4), -40)
        # between words the dialogue speaker plays
        self.assertGreater(self._level(out, fc, 28.5, 0.4), -40)
        # a full mute takes every speaker, and gives them back
        self.assertLess(self._level(out, fl, 20.3, 1.4), -80)
        self.assertLess(self._level(out, fc, 20.3, 1.4), -80)
        self.assertGreater(self._level(out, fl, 22.5, 1.0), -40)


    def test_a_mute_starts_where_it_is_asked_not_at_the_sources_next_audio_frame(self):
        """ffmpeg switches a gate per audio FRAME, at the frame's start. The test track is AC-3,
        32 ms a frame, and this mute is asked for 2 ms into one: ungrouped, the whole frame
        played and the word's first 30 ms with it."""
        import subprocess
        lo = 312 * 0.032 + 0.002                      # 9.986: just inside the frame at 9.984
        out = os.path.join(self.d, "edge.eac3")
        cmd = render.build_audio_command(self.ff, self.src, 0, [(lo, lo + 0.6)], out, "24000/1001",
                                         layout="5.1(side)",
                                         channel_mutes={"FC": [(lo, lo + 0.6)]}, source_channels=6)
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stderr or "")[-400:])
        self.assertLess(self._level(out, 2, lo + 0.014, 0.014), -60)
        self.assertGreater(self._level(out, 2, lo - 0.030, 0.014), -40)     # and not early

    def test_the_whole_mix_fallback_is_regrouped_and_is_one_gate(self):
        """No speaker to isolate: the gate takes the whole mix. One filter per span was 900
        filters for a long film and fifteen seconds of work per two minutes of sound."""
        import channels
        spans = [(i * 2.0, i * 2.0 + 0.5) for i in range(300)]
        cmd = render.build_audio_command("ffmpeg", "/s.mkv", 0, spans, "/a.eac3", "24/1",
                                         full_mutes=[(700.0, 706.0)])
        af = cmd[cmd.index("-af") + 1]
        self.assertTrue(af.startswith(channels.REGROUP + ","), af[:60])
        self.assertEqual(af.count("volume=enable"), 2)          # the words, and the full mutes
        self.assertEqual(af.count("between("), 301)


class TestCutAudio(unittest.TestCase):
    """V3 cut-mode audio: every track trimmed to the kept ranges and concatenated, mutes
    applied after concat in cut-timeline seconds."""

    KEPT = [(0, 100), (200, 1000)]  # frames; removed (100,200)

    def cut(self, indices=(0, 1), mutes=(), rate="24/1"):
        return render.build_cut_audio_command(
            "ffmpeg", "/s.mkv", list(indices), self.KEPT, rate,
            list(mutes), "/a.mkv")

    def test_every_track_is_trimmed_and_mapped(self):
        cmd = self.cut(indices=(0, 1, 2))
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertEqual(fc.count("atrim="), 6)  # 3 tracks x 2 kept ranges
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "-map"],
                         ["[a0]", "[a1]", "[a2]"])

    def test_trims_are_at_original_frame_bounds_in_seconds(self):
        cmd = self.cut(indices=(0,))
        fc = cmd[cmd.index("-filter_complex") + 1]
        # rate 24/1: frame 200 -> 8.333333 s; the cut boundaries are ORIGINAL-domain.
        self.assertIn("atrim=start=0.000000:end=4.166667", fc)
        self.assertIn("atrim=start=8.333333:end=41.666667", fc)
        # concat in kept order, rebaselined per piece.
        self.assertIn("concat=n=2:v=0:a=1", fc)
        self.assertIn("asetpts=PTS-STARTPTS", fc)

    def test_mutes_are_applied_after_concat(self):
        """A mute spanning a cut boundary must not need clipping per piece — the volume
        filter runs on the concat output, where t is cut-timeline seconds."""
        cmd = self.cut(indices=(0,), mutes=[(5.0, 9.0)])
        fc = cmd[cmd.index("-filter_complex") + 1]
        tail = fc.split("concat=n=2:v=0:a=1[c0]")[1]
        self.assertIn("volume=enable='between(t,5.000,9.000)':volume=0", tail)

    def test_no_mutes_still_produces_a_valid_filter(self):
        cmd = self.cut(indices=(0,), mutes=[])
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertTrue(fc.endswith("[c0]anull[a0]"))

    def test_empty_kept_has_no_audio_to_build(self):
        self.assertIsNone(render.build_cut_audio_command(
            "ffmpeg", "/s.mkv", [0], [], "24/1", [], "/a.mkv"))

    def test_unparseable_rate_is_loud(self):
        with self.assertRaises(ValueError):
            self.cut(indices=(0,), rate="not-a-rate")

    def test_multi_track_output_is_a_container_not_an_elementary_stream(self):
        """One elementary stream cannot hold several tracks, so the cut edition's audio
        output must be a container mkvmerge can read back."""
        cmd = self.cut()
        self.assertTrue(cmd[-1].endswith(".mkv"))
        self.assertIn("eac3", cmd)
        self.assertIn("-vn", cmd)


class TestMux(unittest.TestCase):
    def test_uses_mkvmerge_not_the_mp4_muxer(self):
        """MEASURED: ffmpeg's mov/mp4 muxer STRIPS the Dolby Vision configuration record on a plain
        stream copy; matroska preserves it. The library is 96.7% MKV anyway."""
        self.assertEqual(render.build_mux_command("mkvmerge", ["/1.hevc", "/2.hevc"], "/a.eac3", "/out.mkv", fps="25/1"),
                         ["mkvmerge", "-o", "/out.mkv", "--default-duration", "0:25/1fps", "(", "/1.hevc", "/2.hevc", ")", "/a.eac3"],
                         "its pieces, read as the one stream they are")
        cmd = render.build_mux_command("mkvmerge", "/v.hevc", "/a.eac3", "/out.mkv")
        self.assertEqual(cmd[0], "mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/out.mkv")


    def test_the_audio_track_keeps_its_language(self):
        """A bare .eac3 has none, and the edition's only sound read "Unknown" in Plex."""
        cmd = render.build_mux_command("mkvmerge", "/v.hevc", "/a.eac3", "/out.mkv",
                                       audio_language="eng")
        i = cmd.index("--language")
        self.assertEqual(cmd[i:i + 3], ["--language", "0:eng", "/a.eac3"])
        for none in (None, "", "und"):
            self.assertNotIn("--language", render.build_mux_command(
                "mkvmerge", "/v.hevc", "/a.eac3", "/out.mkv", audio_language=none))
        self.assertNotIn("--language", render.build_mux_command(
            "mkvmerge", "/v.hevc", None, "/out.mkv", audio_language="eng"))

    def test_the_frame_rate_is_given_not_left_to_the_streams_own_headers(self):
        """mkvmerge times an elementary stream from the timing each stretch of it declares, and
        a spliced render is stretches from two writers: the source's own packets, and x265's.
        Where they disagree the picture runs long against the sound."""
        cmd = render.build_mux_command("mkvmerge", "/v.hevc", "/a.eac3", "/out.mkv",
                                       fps="24000/1001")
        i = cmd.index("--default-duration")
        self.assertEqual(cmd[i + 1], "0:24000/1001fps")
        self.assertLess(i, cmd.index("/v.hevc"))          # a per-file option goes before its file


class TestPictureLength(unittest.TestCase):
    def test_frames_at_the_films_rate_is_the_length(self):
        ok, why = render.picture_length_verdict(58.4, 1460, "25/1")
        self.assertTrue(ok, why)

    def test_a_picture_stamped_longer_than_its_frames_is_refused_with_both_numbers(self):
        """The September test clip: 1,460 frames at 25 a second, stamped across 85.81 s."""
        ok, why = render.picture_length_verdict(85.81, 1460, "25/1")
        self.assertFalse(ok)
        self.assertIn("85.81", why)
        self.assertIn("58.40", why)

    def test_a_frame_or_two_of_rounding_is_not_a_fault(self):
        self.assertTrue(render.picture_length_verdict(58.4 + 0.05, 1460, "25/1")[0])
        self.assertFalse(render.picture_length_verdict(58.4 + 0.2, 1460, "25/1")[0])

    def test_a_length_that_cannot_be_read_is_refused(self):
        ok, why = render.picture_length_verdict(None, 1460, "25/1")
        self.assertFalse(ok)
        self.assertIn("cannot be read", why)

    def test_the_wrong_cinema_rate_is_caught_on_a_film(self):
        """24 against 23.976 is a tenth of a percent: nothing on a clip, six seconds on a film."""
        frames = 144000                                     # 100 min at 24000/1001
        self.assertFalse(render.picture_length_verdict(frames / 24.0, frames, "24000/1001")[0])

    def test_real_mkvmerge_times_a_spliced_stream_by_the_rate_it_is_given(self):
        """Two stretches written with different timing, joined, as a spliced render is. Left to
        itself mkvmerge stamps each stretch its own way; given the rate, every frame is one
        frame long."""
        import shutil
        import subprocess
        import tempfile
        import probe
        ff, mk = versions.FFMPEG, versions.MKVMERGE
        if not (ff and os.path.exists(ff) and mk and os.path.exists(mk)):
            self.skipTest("needs ffmpeg and mkvmerge")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        parts = []
        for name, fps in (("a", "25"), ("b", "12.5")):
            out = os.path.join(d, name + ".hevc")
            r = subprocess.run([ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                                "testsrc2=size=128x72:rate=%s" % fps, "-frames:v", "25",
                                "-c:v", "libx265", "-x265-params", "log-level=error",
                                "-pix_fmt", "yuv420p", "-f", "hevc", out],
                               capture_output=True, text=True)
            if r.returncode != 0:
                self.skipTest("this ffmpeg cannot encode the test stretches")
            parts.append(out)
        joined = os.path.join(d, "joined.hevc")
        with open(joined, "wb") as f:
            for p in parts:
                with open(p, "rb") as g:
                    f.write(g.read())
        loose, pinned = os.path.join(d, "loose.mkv"), os.path.join(d, "pinned.mkv")
        subprocess.run(render.build_mux_command(mk, joined, None, loose), capture_output=True)
        subprocess.run(render.build_mux_command(mk, joined, None, pinned, fps="25/1"),
                       capture_output=True)
        self.assertEqual(probe.packet_frame_count(pinned), 50)
        self.assertTrue(render.picture_length_verdict(probe.video_span(pinned), 50, "25/1")[0],
                        probe.video_span(pinned))
        # and the reason the rate is given: the same stream, left to its own headers
        self.assertFalse(render.picture_length_verdict(probe.video_span(loose), 50, "25/1")[0],
                         probe.video_span(loose))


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


class EditionTagTests(unittest.TestCase):
    """One edition tag, the filtered one, with the custom filters in it (2026-12-27: Plex reads
    the first tag in a name, and filed Drive's filtered copy under "Theatrical")."""

    DRIVE = "Drive (2011) {edition-Theatrical} [2160p UHD BluRay HDR10 DV HEVC 10bit TrueHD 7.1 Atmos].mkv"

    def test_drives_edition_has_one_tag_where_its_own_tag_was(self):
        self.assertEqual(render.edition_name(self.DRIVE, "PG"),
                         "Drive (2011) {edition-Filtered PG (Theatrical)} "
                         "[2160p UHD BluRay HDR10 DV HEVC 10bit DDP 5.1].mkv")

    def test_the_name_says_what_sound_the_edition_holds_not_the_originals(self):
        """Live-caught 2026-12-28 (Magnet's Automatic, of Drive's two editions on the NAS):
        both said "TrueHD 7.1 Atmos" like the original. The edition holds ONE E-AC3 track of
        at most 5.1 (render.build_audio_command; channels.output_layout)."""
        for src, want in (
            ("Pulp Fiction (1994) [2160p BluRay HDR10 DV HEVC 10bit AC3 5.1]-NAHOM.mkv",
             "Pulp Fiction (1994) [2160p BluRay HDR10 DV HEVC 10bit DDP 5.1]-NAHOM "
             "{edition-Filtered PG}.mkv"),
            ("A (2001) [1080p BluRay x264 DTS-HD MA 7.1].mkv",
             "A (2001) [1080p BluRay HEVC 10bit DDP 5.1] {edition-Filtered PG}.mkv"),
            ("A (2001) [2160p WEB-DL DV HEVC TrueHD Atmos 7.1].mkv",
             "A (2001) [2160p WEB-DL DV HEVC DDP 5.1] {edition-Filtered PG}.mkv"),
            ("A (2001) [2160p UHD BluRay HEVC DTS-X 7.1].mkv",
             "A (2001) [2160p UHD BluRay HEVC DDP 5.1] {edition-Filtered PG}.mkv"),
            ("A (2001) [2160p WEB-DL HEVC DD+ 5.1 Atmos].mkv",
             "A (2001) [2160p WEB-DL HEVC DDP 5.1] {edition-Filtered PG}.mkv"),
            # a narrower track stays as wide as it was
            ("A (2001) [1080p WEB-DL x264 AAC 2.0].mkv",
             "A (2001) [1080p WEB-DL HEVC 10bit DDP 2.0] {edition-Filtered PG}.mkv"),
            ("A (1941) [1080p BluRay x264 FLAC 1.0].mkv",
             "A (1941) [1080p BluRay HEVC 10bit DDP 1.0] {edition-Filtered PG}.mkv"),
            # no width named: none invented
            ("A (2001) [1080p BluRay x264 DTS].mkv",
             "A (2001) [1080p BluRay HEVC 10bit DDP] {edition-Filtered PG}.mkv"),
            # a second track's tag goes: the edition has one
            ("A (2001) [2160p HEVC TrueHD 7.1 Atmos AC3 5.1].mkv",
             "A (2001) [2160p HEVC DDP 5.1] {edition-Filtered PG}.mkv"),
        ):
            self.assertEqual(render.edition_name(src, "PG"), want)

    def test_only_a_sound_tag_inside_square_brackets_is_rewritten(self):
        # a title is never touched, and a name with nothing recognised is left as it is
        for src, want in (
            ("Opus (2025) [1080p WEB-DL x264].mkv",
             "Opus (2025) [1080p WEB-DL HEVC 10bit] {edition-Filtered PG}.mkv"),
            ("DTS Demo Disc (1999).mkv", "DTS Demo Disc (1999) {edition-Filtered PG}.mkv"),
            ("A (2016) [2160p HDR10 DV HEVC 10bit].mkv",
             "A (2016) [2160p HDR10 DV HEVC 10bit] {edition-Filtered PG}.mkv"),
            ("A.2016.2160p.TrueHD.7.1.Atmos-GRP.mkv",
             "A.2016.2160p.TrueHD.7.1.Atmos-GRP {edition-Filtered PG}.mkv"),
        ):
            self.assertEqual(render.edition_name(src, "PG"), want)
        self.assertEqual(render.edition_sound("7.1"), "DDP 5.1")
        self.assertEqual(render.edition_sound("5.1"), "DDP 5.1")
        self.assertEqual(render.edition_sound("2.0"), "DDP 2.0")
        self.assertEqual(render.edition_sound(None), "DDP")

    def test_the_names_width_is_the_encoders_own(self):
        # render keeps its own copy of two numbers (it imports nothing of the engine's)
        import channels
        self.assertEqual(render.SOUND_MAX_CHANNELS, channels.MAX_ENCODER_CHANNELS)
        self.assertEqual(render.SOUND_DOWNMIX, channels.DOWNMIX_TARGET)
        self.assertEqual(channels.output_layout("7.1"), render.SOUND_DOWNMIX)

    def test_a_name_never_carries_two_edition_tags(self):
        for src in (self.DRIVE, "A (2016).mkv", "Already {edition-Filtered PG}.mkv",
                    "X (2001) {edition-Extended} {Edition-Remastered} [4K].mkv"):
            got = render.edition_name(src, "PG", {"also": ["hell"], "keeps": ["Kissing"]})
            self.assertEqual(got.lower().count("{edition-"), 1, got)
            self.assertIn("{edition-Filtered PG", got)

    def test_the_films_own_edition_is_kept_in_brackets_every_one_of_them(self):
        got = render.edition_name("X (2001) {edition-Extended} {Edition-Remastered} [4K].mkv", "G")
        self.assertEqual(got, "X (2001) {edition-Filtered G (Extended, Remastered)} [4K].mkv")

    def test_a_tag_that_is_not_an_edition_is_left_alone(self):
        got = render.edition_name("Arrival (2016) {tmdb-329865} [2160p].mkv", "PG")
        self.assertEqual(got, "Arrival (2016) {tmdb-329865} [2160p] {edition-Filtered PG}.mkv")

    def test_the_custom_filters_follow_the_tier(self):
        """User-dictated: "{edition-Filtered PG} ... start with this and add the custom filters"."""
        self.assertEqual(render.edition_title("PG"), "Filtered PG")
        self.assertEqual(render.edition_title("PG", {"also": ["hell", "ass"], "keeps": []}),
                         "Filtered PG, also hell, ass")
        self.assertEqual(render.edition_title("PG", {"also": ["kissing"], "keeps": [], "told": ["silly words", "gentle wording"]}),
                         "Filtered PG, also kissing, silly words, gentle wording")
        self.assertEqual(render.edition_title("G", {"also": [], "keeps": ["God's name"], "told": ["plain words"]}, detail="count"), "Filtered G, 2 custom filters")
        self.assertEqual(render.edition_title("PG", {"also": [], "keeps": ["Kissing"]}),
                         "Filtered PG, keeps Kissing")
        self.assertEqual(
            render.edition_title("PG-13", {"also": ["2 of Kissing"], "keeps": ["Sex"]}, "Theatrical"),
            "Filtered PG-13, also 2 of Kissing, keeps Sex (Theatrical)")

    def test_two_copies_at_one_tier_that_differ_by_a_switch_are_two_files(self):
        a = render.edition_name("A (2016).mkv", "PG")
        b = render.edition_name("A (2016).mkv", "PG", {"also": ["Kissing"], "keeps": []})
        self.assertNotEqual(a, b)

    def test_nothing_a_file_name_cannot_hold_reaches_it(self):
        got = render.edition_name("A (2016).mkv", "PG", {"also": ["a/b:c", "{x}", "  "], "keeps": []})
        self.assertEqual(got, "A (2016) {edition-Filtered PG, also a b c, x}.mkv")
        self.assertNotIn("/", got)

    def test_a_long_list_is_counted_and_a_name_too_long_for_the_nas_drops_it(self):
        many = {"also": ["word%d" % i for i in range(30)], "keeps": []}
        self.assertEqual(render.edition_name("A (2016).mkv", "PG", many),
                         "A (2016) {edition-Filtered PG, 30 custom filters}.mkv")
        one = {"also": ["hell"], "keeps": []}
        long_src = "L" * 205 + " (1999).mkv"
        got = render.edition_name(long_src, "PG", one)
        self.assertTrue(got.endswith("{edition-Filtered PG}.mkv"), got)
        self.assertEqual(render.edition_title("PG", one, detail="count"), "Filtered PG, 1 custom filter")

    def test_every_name_that_can_fit_leaves_room_for_the_staged_upload(self):
        many = {"also": ["w%d" % i for i in range(9)], "keeps": ["Graphic Violence", "Sex"]}
        for n in (10, 80, 140, 170, 190):
            got = render.edition_name("L" * n + " (1999) {edition-Theatrical}.mkv", "PG", many)
            self.assertLessEqual(len((got + ".part").encode("utf-8")), 255, n)

    def test_a_dot_in_a_title_with_no_extension_is_not_an_extension(self):
        self.assertEqual(render.edition_name("Dr. Strangelove (1964)", "G"),
                         "Dr. Strangelove (1964) {edition-Filtered G}.mkv")

    def test_garbage_is_total(self):
        for custom in (None, 7, "hell", [], {"also": "hell"}, {"also": [None, 3], "keeps": {}}):
            self.assertTrue(render.edition_name("A (2016).mkv", "PG", custom).endswith(".mkv"))
        self.assertEqual(render.edition_name(None, None), "{edition-Filtered PG}.mkv")


if __name__ == "__main__":
    unittest.main()


class NeverTouchesTheOriginalTests(unittest.TestCase):
    """The standing constraint on this whole project, in Adam's words: "Never modify or overwrite
    original media files. All outputs are sidecars or new files." It is the one rule where a single
    violation is unrecoverable — the source is a 33 GB file he owns and there is no undo."""

    SOURCES = [
        "A Film (1999) [2160p BluRay DV HEVC]-GRP.mkv",
        "No Extension",
        "Dотс and ünicode (2020).mkv",
        "Already {edition-Filtered PG}.mkv",
        "a.b.c.multi.dot.name.mkv",
    ]

    def test_the_edition_name_is_never_the_source_name(self):
        for src in self.SOURCES:
            for tier in ("G", "PG", "PG-13"):
                self.assertNotEqual(render.edition_name(src, tier), os.path.basename(src),
                                    "%s at %s" % (src, tier))

    def test_two_tiers_of_one_film_are_different_files(self):
        """Without the tier in the name, two filtered versions are indistinguishable in Plex and
        the second would overwrite the first."""
        src = self.SOURCES[0]
        names = {render.edition_name(src, t) for t in ("G", "PG", "PG-13")}
        self.assertEqual(len(names), 3)

    def test_a_file_with_no_extension_still_gets_one(self):
        """An output with no extension is not a Matroska file to any muxer or player."""
        self.assertTrue(render.edition_name("No Extension", "PG").endswith(".mkv"))

    def test_the_edition_name_carries_no_directory_component(self):
        """It is joined to an output directory by the caller. A name carrying a path could escape
        that directory and land beside — or on — the source."""
        got = render.edition_name("/volume1/Media/Movies/A Film (1999).mkv", "PG")
        self.assertNotIn("/", got)

    def test_re_filtering_an_already_filtered_file_does_not_collide_with_it(self):
        src = "Already {edition-Filtered PG}.mkv"
        self.assertNotEqual(render.edition_name(src, "PG"), src)
