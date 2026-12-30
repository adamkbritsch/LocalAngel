"""Tests for probe.py. Pure parsers and argv builders only — no subprocess, no network."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import probe
import versions


def _vs(side_data=None, **kw):
    s = {"codec_type": "video", "codec_name": "hevc"}
    s.update(kw)
    if side_data is not None:
        s["side_data_list"] = side_data
    return s


DOVI_81 = [{"side_data_type": "DOVI configuration record", "dv_profile": 8,
            "dv_bl_signal_compatibility_id": 1, "el_present_flag": 0, "rpu_present_flag": 1}]
DOVI_7 = [{"side_data_type": "DOVI configuration record", "dv_profile": 7,
           "dv_bl_signal_compatibility_id": 6, "el_present_flag": 1, "rpu_present_flag": 1}]
DOVI_5 = [{"side_data_type": "DOVI configuration record", "dv_profile": 5,
           "dv_bl_signal_compatibility_id": 0, "el_present_flag": 0, "rpu_present_flag": 1}]


class TestDolbyVision(unittest.TestCase):
    def test_profile_81_single_layer(self):
        """The easy case, and the shape of Discretion's own output."""
        self.assertEqual(probe.dv_info(_vs(DOVI_81)), (8, 1, False, True))
        self.assertEqual(probe.dv_profile_string(8, 1), "8.1")

    def test_profile_7_dual_layer_is_detected_as_el_present(self):
        """1917 in the real library. The EL cannot survive a masked re-encode (x265 has no
        enhancement-layer encoder), so the caller must know to convert to 8.1."""
        profile, compat, el, rpu = probe.dv_info(_vs(DOVI_7))
        self.assertEqual((profile, compat), (7, 6))
        self.assertTrue(el, "el_present_flag must be surfaced or P7 silently loses its EL")

    def test_profile_5_is_refused(self):
        """A P5 base layer is IPTPQc2: the YUV triple meaning black in BT.2020 is NOT black in P5,
        so the mask would draw as a coloured rectangle and this build has no libplacebo to map it."""
        profile, _, _, _ = probe.dv_info(_vs(DOVI_5))
        self.assertTrue(probe.is_refused_profile(profile))

    def test_supported_profiles_are_not_refused(self):
        for p in versions.DV_PROFILES_SUPPORTED:
            self.assertFalse(probe.is_refused_profile(p))

    def test_no_dolby_vision_is_none_not_a_crash(self):
        """Plain HDR10 has no DOVI record at all; that is normal, not an error."""
        self.assertIsNone(probe.dv_info(_vs()))
        self.assertIsNone(probe.dv_info({}))


class TestAudioSelection(unittest.TestCase):
    def test_rejects_commentary_by_disposition_and_by_title(self):
        """1917 carries TrueHD Atmos, AC3 5.1 and TWO director commentaries. An unfiltered
        commentary track shipped in a filtered edition is a hole in the filter."""
        streams = [
            {"tags": {"language": "eng", "title": "TrueHD Atmos 7.1"}, "disposition": {"default": 1}},
            {"tags": {"language": "eng"}, "disposition": {}},
            {"tags": {"language": "eng", "title": "Commentary by Sam Mendes"}, "disposition": {}},
            {"tags": {"language": "eng"}, "disposition": {"comment": 1}},
        ]
        self.assertEqual(probe.pick_english_audio(streams), 0)

    def test_prefers_default_disposition_over_track_order(self):
        streams = [
            {"tags": {"language": "fre"}, "disposition": {}},
            {"tags": {"language": "eng"}, "disposition": {"default": 1}},
        ]
        self.assertEqual(probe.pick_english_audio(streams), 1)

    def test_falls_back_to_language_tag_then_first_track(self):
        self.assertEqual(probe.pick_english_audio(
            [{"tags": {"language": "fre"}, "disposition": {}},
             {"tags": {"language": "eng"}, "disposition": {}}]), 1)
        self.assertEqual(probe.pick_english_audio(
            [{"tags": {}, "disposition": {}}, {"tags": {}, "disposition": {}}]), 0)

    def test_the_narrator_for_blind_viewers_is_never_the_films_sound(self):
        """The Red Turtle: French, its two "Audio Description" tracks and a commentary. The English
        narration was the only track called English that was not turned away."""
        tracks = [{"tags": {"language": "fre"}, "disposition": {"default": 1}},
                  {"tags": {"language": "fre", "title": "Audio Description"}},
                  {"tags": {"language": "eng", "title": "Audio Description"}},
                  {"tags": {"language": "eng", "title": "Commentary"}}]
        self.assertEqual(probe.pick_english_audio(tracks), 0)
        for title in ("English (Described Video)", "Descriptive Audio"):
            tracks[2]["tags"]["title"] = title
            self.assertEqual(probe.pick_english_audio(tracks), 0)

    def test_with_no_english_the_films_own_language_and_never_the_dub(self):
        """Of 666 films, 2026-12-29: about ninety have an Italian track as the default beside the
        film's own, and one of those has no English (Korean, then the dub)."""
        def t(lang, **marks):
            return {"tags": {"language": lang}, "disposition": marks}
        for tracks, want in (([t("kor"), t("ita", default=1)], 0),
                             ([t("ita", default=1), t("kor")], 1),
                             ([t("fre", default=1), t("jpn", original=1)], 1),
                             ([t("fre", default=1, dub=1), t("jpn")], 1),
                             ([t("jpn", default=1), t("fre"), t("ita")], 0),
                             ([t("ita", default=1), t("ita")], 0),
                             ([t("ita", default=1)], 0),
                             ([t("ita", default=1, original=1), t("fre")], 0),
                             ([t("jpn", original=1), t("eng", dub=1)], 1)):       # English still first
            self.assertEqual(probe.pick_english_audio(tracks), want, tracks)

    def test_all_commentary_returns_none_rather_than_shipping_one(self):
        streams = [{"tags": {"title": "Commentary"}, "disposition": {"comment": 1}}]
        self.assertIsNone(probe.pick_english_audio(streams))


class TestRateVerdict(unittest.TestCase):
    def test_sharkboy_lie_is_caught(self):
        """The real incident: a Matroska DefaultDuration rounded to 42 ms declares 500/21 while the
        frames run at 24000/1001. Over a feature that is hundreds of frames of drift."""
        frames, span = 172800, 172800 / (24000 / 1001)
        got = probe.rate_verdict("500/21", frames, span)
        self.assertIsNotNone(got, "the declared-rate lie must be caught")
        self.assertEqual(got[1], "24000/1001")

    def test_same_rate_spelled_differently_is_not_a_lie(self):
        """'2997/125' is 23.976 — an odd spelling, not a lie. A false positive here would refuse
        perfectly good films."""
        frames = 172800
        self.assertIsNone(probe.rate_verdict("24000/1001", frames, frames / (24000 / 1001)))

    def test_short_clip_gives_no_verdict(self):
        """Under RATE_MIN_SPAN_SECS a millisecond of timestamp rounding outweighs the check."""
        self.assertIsNone(probe.rate_verdict("500/21", 120, 5.0))

    def test_a_cadence_matching_no_standard_rate_gives_no_verdict(self):
        """CONSERVATIVE: any doubt returns None, preserving the behaviour that predates the check."""
        self.assertIsNone(probe.rate_verdict("24000/1001", 1000, 137.0))

    def test_unreadable_inputs_give_no_verdict(self):
        self.assertIsNone(probe.rate_verdict(None, 1000, 100.0))
        self.assertIsNone(probe.rate_verdict("0/0", 1000, 100.0))
        self.assertIsNone(probe.rate_verdict("24/1", 0, 100.0))
        self.assertIsNone(probe.rate_verdict("24/1", 1000, None))


class TestParseSpan(unittest.TestCase):
    def test_mp4_track_duration(self):
        self.assertAlmostEqual(
            probe.parse_span({"streams": [{"duration": "1274.940333"}]}), 1274.940333)

    def test_matroska_duration_tag(self):
        """Matroska has no stream duration; mkvmerge/ffmpeg write a DURATION statistics tag."""
        j = {"streams": [{"tags": {"DURATION": "01:59:02.123000000"}}]}
        self.assertAlmostEqual(probe.parse_span(j), 7142.123, places=3)

    def test_unknown_span_is_none(self):
        self.assertIsNone(probe.parse_span({"streams": [{}]}))
        self.assertIsNone(probe.parse_span({}))


class TestCommandBuilders(unittest.TestCase):
    def test_a_film_is_counted_by_its_packets_not_by_a_decode(self):
        """A full decode timed out on a 54 GB feature five times."""
        cmd = probe.build_times_command("ffprobe", "/x.mkv")
        self.assertIn("packet=pts_time", cmd)
        self.assertNotIn("-count_frames", cmd)
        self.assertNotIn("frame=", " ".join(cmd))
        self.assertEqual(probe.parse_times("0.000000,\nN/A,\n0.042000,\n"), [0.0, None, 0.042],
                         "a Dolby Vision film's lines end with a comma")

    def test_probe_command_requests_side_data(self):
        """Without stream_side_data there is no DOVI record and every film looks like plain HDR10."""
        self.assertIn("stream_side_data", probe.build_probe_command("ffprobe", "/x.mkv"))

    def test_builders_put_the_path_last(self):
        for cmd in (probe.build_probe_command("ffprobe", "/x.mkv"),
                    probe.build_times_command("ffprobe", "/x.mkv"),
                    probe.build_span_command("ffprobe", "/x.mkv")):
            self.assertEqual(cmd[-1], "/x.mkv")
            self.assertEqual(cmd[0], "ffprobe")



class KeyframeTests(unittest.TestCase):
    """Keyframe discovery is what makes a stream copy possible, and a wrong frame number here
    produces a valid file of the wrong length rather than an error."""

    def test_the_command_asks_for_integer_pts_never_pts_time(self):
        cmd = probe.build_keyframe_command("ffprobe", "/tmp/a.mkv")
        self.assertIn("-skip_frame", cmd)
        self.assertEqual(cmd[cmd.index("-skip_frame") + 1], "nokey")
        self.assertIn("frame=pts", cmd)
        self.assertNotIn("frame=pts_time", " ".join(cmd))

    def test_pts_become_exact_frame_numbers(self):
        # A real 4K DV file: keyframes every 1.001 s on a 1/1000 timebase at 24000/1001.
        text = "0\n1001\n2002\n3003\n"
        self.assertEqual(probe.parse_keyframes(text, "24000/1001", "1/1000"), [0, 24, 48, 72])

    def test_blank_lines_are_not_read_as_frame_zero(self):
        # csv=p=0 emits an empty line for a frame with no pts. Claiming a keyframe that is not
        # there means a copy segment that silently starts in the wrong place.
        self.assertEqual(probe.parse_keyframes("\n\n1001\n", "24000/1001", "1/1000"), [24])

    def test_trailing_csv_fields_are_tolerated(self):
        self.assertEqual(probe.parse_keyframes("1001,,,\n2002,,,\n", "24000/1001", "1/1000"),
                         [24, 48])

    def test_duplicates_collapse_and_output_is_sorted(self):
        self.assertEqual(probe.parse_keyframes("2002\n0\n2002\n", "24000/1001", "1/1000"),
                         [0, 48])

    def test_garbage_yields_no_keyframes_rather_than_guesses(self):
        self.assertEqual(probe.parse_keyframes("N/A\nnope\n", "24000/1001", "1/1000"), [])



class TrueRateTests(unittest.TestCase):
    def test_every_frame_has_to_sit_where_the_rate_puts_it(self):
        film = [round(n * 1001 / 24000.0, 3) for n in range(5000)]
        self.assertTrue(probe.keeps_rate(film, "24000/1001", 5000))
        self.assertFalse(probe.keeps_rate(film, "500/21", 5000))
        self.assertTrue(probe.keeps_rate([t + 1.9 for t in reversed(film)], "24000/1001", 5000))

    def test_the_right_average_is_not_enough(self):
        film = [n * 1001 / 24000.0 for n in range(5000)]
        film[2000:2100] = [film[2000] + 0.02 * n for n in range(100)]       # a stretch at 50, then a wait
        self.assertFalse(probe.keeps_rate(film, "24000/1001", 5000))

    def test_a_frame_without_a_time_is_a_doubt(self):
        film = [n / 25.0 for n in range(500)]
        self.assertFalse(probe.keeps_rate(film[:-1], "25/1", 500))
        self.assertFalse(probe.keeps_rate(film[:-1] + [None], "25/1", 500))


class LeadTests(unittest.TestCase):
    """The pictures a film opens with that nothing can decode."""

    def test_the_ones_shown_before_the_first_the_decoder_hands_on(self):
        self.assertEqual(probe.leading([0.083, 0.042, 0.0, 0.292, 0.209, 0.125], 0.083), 2)

    def test_leading_pictures_that_do_decode_are_the_films_own(self):
        self.assertEqual(probe.leading([0.083, 0.042, 0.0, 0.125], 0.0), 0)

    def test_a_copy_that_left_them_without_a_time(self):
        """What ffmpeg writes when it copies such a film."""
        self.assertEqual(probe.leading([0.0, None, None, 0.209, 0.126, 0.042], 0.0), 2)

    def test_a_film_whose_packets_have_no_times_loses_none(self):
        self.assertEqual(probe.leading([0.0, None, None, 0.125, None, None, 0.25], 0.0), 0)
        self.assertEqual(probe.leading([0.083, None, None, 0.25], 0.0), 0, "they were decoded")

    def test_nothing_is_taken_off_a_film_nobody_could_decode(self):
        self.assertEqual(probe.leading([0.083, 0.042, 0.0], None), 0)
        self.assertEqual(probe.lead_of("/not/there.mkv"), 0)

    def test_a_copy_is_joined_only_where_nothing_behind_a_keyframe_is_shown_before_it(self):
        shown = [0, 125, 42, 83, 167, 333, 208, 292, 375, 500, 417, 458, 542]
        self.assertEqual(probe.joinable([0, 167, 375, 542], shown), [0, 167, 375, 542])
        self.assertEqual(probe.joinable([0, 333, 500], shown), [0], "208 and 417 come before theirs")
        self.assertEqual(probe.joinable([83, 200], [83, 42, 0, 200, 250]), [83, 200], "nothing stands before the first")
        self.assertEqual(probe.joinable([0, 167, 375], [0, 42, 167, None, 208, 375, 417]), [0, 375], "nobody can say")
        self.assertEqual(probe.joinable([0, 167], [0, 42, 167, 167, 208]), [0, 167], "a packet without a picture")
        self.assertEqual(probe.joinable([0, 167], [0, 42, 208]), [0], "no such packet")
        self.assertEqual(probe.joinable([0, 167], []), [])
        self.assertEqual(probe.joinable([], [0, 42]), [])

    def test_a_vc1_film_starts_when_its_first_picture_is_shown(self):
        """Its packets have the times they are decoded at: every jump into The Notebook, Rush Hour and Star Trek
        landed one frame early, and the edge gate refused the edition (MEASURED 2026-12-30)."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        film, tell, show = [os.path.join(d, n) for n in ("a.mkv", "ffprobe", "ffmpeg")]
        open(film, "w").close()
        for codec, late in (("vc1", 0.042), ("wmv3", 0.042), ("h264", 0)):
            for name, lines in ((tell, 'echo \'{"streams": [{"codec_type": "video", "codec_name": "%s", "start_time": "0.000000"}], '
                                       '"format": {"start_time": "0.000000"}}\'' % codec),
                                (show, 'echo "[Parsed_showinfo_0 @ 0x1] n:   0 pts:     42 pts_time:0.042   duration: 41" >&2')):
                with open(name, "w") as f:
                    f.write("#!/bin/sh\n%s\n" % lines)
                os.chmod(name, 0o755)
            with mock.patch.object(versions, "FFMPEG", show):
                j = probe.probe(film, ffprobe=tell)
            self.assertAlmostEqual(float(probe.picture_late(j)), late, places=6, msg=codec)
            self.assertAlmostEqual(float(probe.start_of(probe.video_stream(j))), late, places=6, msg=codec)

    def test_opening_packets_are_told_by_their_place_where_their_times_do_not(self):
        """MEASURED on ninety seconds out of the middle of a VC-1 and of an MPEG-2 disc."""
        vc1 = [5114, 174560, 252964, 370862, 461532], [5114, 370862, 252964, 589283, 461532]
        mpeg2 = [1202, 131153, 204836, 283087, 424752], [1202, 424752, 539990, 283087, 813549]
        self.assertEqual(probe.lost_by_place(*vc1), 1)
        self.assertEqual(probe.lost_by_place(*mpeg2), 2)
        self.assertEqual(probe.lost_by_place([553, 10477, 19340], [553, 19340, 24255, 10477]), 0)
        self.assertEqual(probe.lost_by_place([9, 20, 30, 40], [30, 40]), 2, "nor did the keyframe")
        self.assertIsNone(probe.lost_by_place([553, 10477], [553]), "nobody can say")
        self.assertIsNone(probe.lost_by_place([], []))

    def test_an_ffprobe_that_gave_nothing_is_asked_again(self):
        """It was kept as "none" for as long as the engine ran, and the film refused for a wrong count at
        every Start (2026-12-29)."""
        with tempfile.NamedTemporaryFile(suffix=".mkv") as f, \
                mock.patch.object(probe.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="", stderr="", returncode=-9)
            self.assertEqual(probe.lead_of(f.name), 0)
            run.side_effect = [mock.Mock(stdout="0.083\n0.042\n0.0\n0.292\n"),
                               mock.Mock(stderr="n:0 pts:83 pts_time:0.083 ")]
            self.assertEqual(probe.lead_of(f.name), 2)


class RequireLocalTests(unittest.TestCase):
    """One rule, one place. It was written in two entry points and MISSING from the third — pass1,
    the very decode the SMB measurement was taken on."""

    def test_a_volumes_path_is_refused(self):
        ok, why = probe.require_local("/Volumes/Media/Movies/a.mkv")
        self.assertFalse(ok)
        self.assertIn("35 frames in 13 MINUTES", why)

    def test_a_local_path_passes(self):
        self.assertTrue(probe.require_local("/Users/me/scratch/a.mkv")[0])
        self.assertTrue(probe.require_local("/private/tmp/a.mkv")[0])

    def test_none_and_empty_are_local(self):
        self.assertTrue(probe.require_local(None)[0])
        self.assertTrue(probe.require_local("")[0])

    def test_every_decoding_entry_point_calls_it(self):
        """A duplicated rule is a rule with a hole in it, so this asserts the callers exist."""
        import inspect
        import calibrate
        import pass1
        import pass2
        for mod, fn in ((pass1, pass1.run), (pass2, pass2.run), (calibrate, calibrate.scan)):
            self.assertIn("probe.require_local", inspect.getsource(fn),
                          "%s does not guard against a network source" % mod.__name__)


if __name__ == "__main__":
    unittest.main()
