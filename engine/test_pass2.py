"""Pass 2's pure planning and selection, asserted without touching a file or an encoder."""

import json
import os
import shutil
import tempfile
import unittest

import pass2
import render
import segmap


def _m(mid, category, label, a, b, decision="pending", **kw):
    d = {"id": mid, "category": category, "label": label, "start_frame": a, "end_frame": b,
         "shot_id": 0, "severity": 3, "confidence": 0.8, "bucket": "review",
         "decision": decision, "coarse_boxes": [], "also": []}
    d.update(kw)
    return d


class SelectionTests(unittest.TestCase):
    def test_only_mask_decisions_are_rendered(self):
        sm = {"moments": [
            _m("a", "nudity", "X", 10, 20, "black_box"),
            _m("b", "nudity", "X", 30, 40, "blackout"),
            _m("c", "nudity", "X", 50, 60, "doesnt_count"),
            _m("d", "nudity", "X", 70, 80, "skip"),
            _m("e", "nudity", "X", 90, 99, "pending"),
        ]}
        self.assertEqual([m["id"] for m in pass2.approved_visual(sm)], ["a", "b"])

    def test_language_is_never_a_visual_mask(self):
        sm = {"moments": [_m("a", "language", "profanity", 10, 20, "mute")]}
        self.assertEqual(pass2.approved_visual(sm), [])
        self.assertEqual([m["id"] for m in pass2.approved_mutes(sm)], ["a"])

    def test_bleep_is_accepted_as_a_mute(self):
        sm = {"moments": [_m("a", "language", "slur", 10, 20, "bleep")]}
        self.assertEqual([m["id"] for m in pass2.approved_mutes(sm)], ["a"])


class MuteSpanTests(unittest.TestCase):
    def test_frame_range_covers_whole_frames(self):
        # [24, 48) at 24 fps is exactly one second starting at t=1.0 — NOT the midpoint rule, which
        # would clip half a frame off each end of every word.
        spans = pass2.mute_spans([_m("a", "language", "p", 24, 48, "mute")], "24/1")
        self.assertEqual(len(spans), 1)
        self.assertAlmostEqual(spans[0][0], 1.0, places=6)
        self.assertAlmostEqual(spans[0][1], 2.0, places=6)

    def test_ntsc_rate_is_rational_not_float(self):
        spans = pass2.mute_spans([_m("a", "language", "p", 24000, 48000, "mute")], "24000/1001")
        self.assertAlmostEqual(spans[0][0], 24000 * 1001 / 24000.0, places=6)

    def test_adjacent_spans_merge(self):
        spans = pass2.mute_spans([_m("a", "language", "p", 0, 24, "mute"),
                                  _m("b", "language", "p", 12, 36, "mute"),
                                  _m("c", "language", "p", 100, 124, "mute")], "24/1")
        self.assertEqual(len(spans), 2)
        self.assertAlmostEqual(spans[0][1], 1.5, places=6)

    def test_empty_span_is_dropped(self):
        self.assertEqual(pass2.mute_spans([_m("a", "language", "p", 10, 10, "mute")], "24/1"), [])


class SampleTests(unittest.TestCase):
    def test_samples_are_filtered_by_label_and_span(self):
        m = _m("a", "nudity", "BUTTOCKS_EXPOSED", 100, 200, "black_box")
        dets = [(100, "BUTTOCKS_EXPOSED", 0.9, (0.1, 0.1, 0.2, 0.2)),
                (112, "FEET_EXPOSED", 0.9, (0.5, 0.5, 0.1, 0.1)),     # wrong label
                (300, "BUTTOCKS_EXPOSED", 0.9, (0.1, 0.1, 0.2, 0.2)),  # outside the span
                (112, "BUTTOCKS_EXPOSED", 0.8, (0.11, 0.1, 0.2, 0.2))]
        s = pass2.samples_for(m, dets)
        self.assertEqual([f for f, _b in s], [100, 112])

    def test_also_labels_join_the_same_track(self):
        m = _m("a", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, "black_box",
               also=["BELLY_EXPOSED"])
        dets = [(0, "BELLY_EXPOSED", 0.7, (0.2, 0.4, 0.2, 0.2))]
        self.assertEqual(len(pass2.samples_for(m, dets)), 1)

    def test_multiple_boxes_on_one_frame_stay_together(self):
        m = _m("a", "nudity", "X", 0, 100, "black_box")
        dets = [(12, "X", 0.9, (0.1, 0.1, 0.1, 0.1)), (12, "X", 0.8, (0.6, 0.1, 0.1, 0.1))]
        s = pass2.samples_for(m, dets)
        self.assertEqual(len(s), 1)
        self.assertEqual(len(s[0][1]), 2)


class TrackFallbackTests(unittest.TestCase):
    def test_blackout_decision_is_honoured_directly(self):
        t = pass2.track_for(_m("a", "nudity", "X", 10, 20, "blackout"), [], "24/1", 12)
        self.assertTrue(t["escalated_to_blackout"])
        self.assertEqual(t["keyframes"], [])

    def test_box_with_no_detections_and_no_coarse_box_blacks_out(self):
        # The spec's rule: fall back to blackout where localisation is not real, NEVER to a guess.
        t = pass2.track_for(_m("a", "nudity", "X", 10, 20, "black_box"), [], "24/1", 12)
        self.assertTrue(t["escalated_to_blackout"])
        self.assertIn("nothing was localised", t["escalation_reason"])

    def test_box_with_no_detections_falls_back_to_its_coarse_box(self):
        m = _m("a", "nudity", "X", 10, 30, "black_box",
               coarse_boxes=[(0.3, 0.3, 0.1, 0.1)], peak_frame=12)
        t = pass2.track_for(m, [], "24/1", 12)
        self.assertFalse(t["escalated_to_blackout"])
        self.assertTrue(t["keyframes"])

    def test_manual_keyframes_are_never_rebuilt(self):
        edited = {"id": "a", "label": "X", "start_frame": 10, "end_frame": 20,
                  "keyframes": [{"frame": 10, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1,
                                 "manual": True}],
                  "escalated_to_blackout": False}
        sm = {"media": {"rate": "24/1"},
              "moments": [_m("a", "nudity", "X", 10, 20, "black_box", tracks=edited)]}
        out = pass2.build_tracks(sm, [], 12)
        self.assertEqual(out[0]["keyframes"][0]["x"], 0.5)


class DigestTests(unittest.TestCase):
    def _sm(self, **kw):
        m = _m("a", "nudity", "X", 10, 20, "black_box")
        m.update(kw)
        return {"moments": [m]}

    def test_same_decisions_same_digest(self):
        self.assertEqual(pass2.decisions_digest(self._sm()),
                         pass2.decisions_digest(self._sm()))

    def test_changing_a_decision_changes_the_digest(self):
        self.assertNotEqual(pass2.decisions_digest(self._sm()),
                            pass2.decisions_digest(self._sm(decision="blackout")))

    def test_confidence_and_bucket_do_not_change_the_digest(self):
        # Re-running Pass 1 at a different threshold moves both without moving a single approved
        # mask; a digest that reacted would throw away hours of finished segments for nothing.
        self.assertEqual(pass2.decisions_digest(self._sm()),
                         pass2.decisions_digest(self._sm(confidence=0.11, bucket="low_confidence")))

    def test_pending_moments_are_not_in_the_digest(self):
        base = {"moments": [_m("a", "nudity", "X", 10, 20, "black_box")]}
        plus = {"moments": [_m("a", "nudity", "X", 10, 20, "black_box"),
                            _m("z", "nudity", "X", 90, 99, "pending")]}
        self.assertEqual(pass2.decisions_digest(base), pass2.decisions_digest(plus))

    def test_a_manual_keyframe_edit_changes_the_digest(self):
        k = {"frame": 10, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1, "manual": True}
        a = self._sm(tracks={"keyframes": [k]})
        b = self._sm(tracks={"keyframes": [dict(k, x=0.6)]})
        self.assertNotEqual(pass2.decisions_digest(a), pass2.decisions_digest(b))


class PlanTests(unittest.TestCase):
    def test_segments_tile_the_whole_film_with_no_gap_or_overlap(self):
        cuts = list(range(1000, 60000, 1000))
        segs = pass2.plan_segments(cuts, 60000, "24/1", seg_seconds=300)
        self.assertEqual(segs[0][0], 0)
        self.assertEqual(segs[-1][1], 60000)
        for (a, b), (c, _d) in zip(segs, segs[1:]):
            self.assertLess(a, b)
            self.assertEqual(b, c)

    def test_every_boundary_is_a_cut(self):
        cuts = list(range(1000, 60000, 1000))
        segs = pass2.plan_segments(cuts, 60000, "24/1", seg_seconds=300)
        for _a, b in segs[:-1]:
            self.assertIn(b, cuts)

    def test_a_film_with_no_cuts_still_tiles(self):
        segs = pass2.plan_segments([], 30000, "24/1", seg_seconds=300)
        self.assertEqual(segs[0][0], 0)
        self.assertEqual(segs[-1][1], 30000)


class SegdirTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_matching_identity_is_reused(self):
        ident = {"fingerprint": "abc", "decisions": "1111"}
        d = os.path.join(self.tmp, "segments")
        pass2.ensure_segdir(d, ident)
        with open(os.path.join(d, "seg0000.hevc"), "w") as f:
            f.write("x")
        _p, reused = pass2.ensure_segdir(d, ident)
        self.assertTrue(reused)
        self.assertTrue(os.path.exists(os.path.join(d, "seg0000.hevc")))

    def test_changed_identity_wipes_rather_than_mixes(self):
        d = os.path.join(self.tmp, "segments")
        pass2.ensure_segdir(d, {"fingerprint": "abc", "decisions": "1111"})
        with open(os.path.join(d, "seg0000.hevc"), "w") as f:
            f.write("x")
        _p, reused = pass2.ensure_segdir(d, {"fingerprint": "abc", "decisions": "2222"})
        self.assertFalse(reused)
        self.assertFalse(os.path.exists(os.path.join(d, "seg0000.hevc")))

    def test_corrupt_manifest_wipes(self):
        d = os.path.join(self.tmp, "segments")
        pass2.ensure_segdir(d, {"a": 1})
        with open(os.path.join(d, "manifest.json"), "w") as f:
            f.write("{not json")
        _p, reused = pass2.ensure_segdir(d, {"a": 1})
        self.assertFalse(reused)


class MasteringTests(unittest.TestCase):
    SD = {"side_data_type": "Mastering display metadata",
          "red_x": "34000/50000", "red_y": "16000/50000",
          "green_x": "13250/50000", "green_y": "34500/50000",
          "blue_x": "7500/50000", "blue_y": "3000/50000",
          "white_point_x": "15635/50000", "white_point_y": "16450/50000",
          "min_luminance": "1/10000", "max_luminance": "10000000/10000"}

    def test_fractions_become_x265_units(self):
        s = render.mastering_to_x265(self.SD)
        self.assertEqual(s, "G(13250,34500)B(7500,3000)R(34000,16000)"
                            "WP(15635,16450)L(10000000,1)")

    def test_it_round_trips_the_fallback_constant(self):
        self.assertEqual(render.mastering_to_x265(self.SD), render.FALLBACK_MASTER_DISPLAY)

    def test_a_different_denominator_is_rescaled_not_truncated(self):
        sd = dict(self.SD, red_x="680/1000")          # same 0.68, spelled differently
        self.assertIn("R(34000,", render.mastering_to_x265(sd))

    def test_incomplete_block_is_none_not_partial(self):
        sd = dict(self.SD)
        del sd["blue_y"]
        self.assertIsNone(render.mastering_to_x265(sd))

    def test_content_light_level(self):
        self.assertEqual(render.content_light_to_x265({"max_content": 1000, "max_average": 400}),
                         "1000,400")
        self.assertIsNone(render.content_light_to_x265({"max_content": None}))

    def test_probe_reads_frames_not_streams(self):
        cmd = render.build_mastering_probe_command("ffprobe", "/tmp/a.mkv")
        self.assertIn("-show_frames", cmd)
        self.assertIn("%+#1", cmd)
        self.assertNotIn("-show_streams", cmd)


class MuxTests(unittest.TestCase):
    def test_no_audio_track_still_muxes(self):
        cmd = render.build_mux_command("mkvmerge", "v.hevc", None, "out.mkv")
        self.assertNotIn(None, cmd)
        self.assertEqual(cmd[-1], "v.hevc")

    def test_audio_is_appended_after_video(self):
        cmd = render.build_mux_command("mkvmerge", "v.hevc", "a.eac3", "out.mkv")
        self.assertEqual(cmd[-2:], ["v.hevc", "a.eac3"])


class EncodeCommandTests(unittest.TestCase):
    def test_first_segment_has_no_seek(self):
        import timing
        self.assertIsNone(timing.seek_seconds(0, "24/1"))
        cmd = render.build_seg_decode_command("ffmpeg", "in.mkv", None, 100, "")
        self.assertNotIn("-ss", cmd)

    def test_ffmpegs_libx265_wrapper_is_never_used(self):
        # The 23-frame RPU misalignment can only happen through ffmpeg's own encoder. Decode only.
        cmd = render.build_seg_decode_command("ffmpeg", "in.mkv", 1.5, 100, "drawbox@m0=x=0")
        self.assertNotIn("libx265", cmd)
        self.assertNotIn("-dolbyvision", cmd)
        self.assertIn("yuv4mpegpipe", cmd)

    def test_x265_gets_the_rpu_and_a_hard_vbv_cap(self):
        cmd = render.build_x265_command("x265", "seg.rpu", "seg.hevc", 72)
        self.assertEqual(cmd[cmd.index("--dolby-vision-rpu") + 1], "seg.rpu")
        self.assertEqual(cmd[cmd.index("--dolby-vision-profile") + 1], "8.1")
        self.assertEqual(cmd[cmd.index("--vbv-maxrate") + 1], "72000")
        self.assertEqual(cmd[cmd.index("--vbv-bufsize") + 1], "72000")
        self.assertIn("--aud", cmd)             # one access unit per frame = countable
        self.assertIn("--repeat-headers", cmd)  # makes byte-concat of segments valid


class RpuSliceConfigTests(unittest.TestCase):
    def test_whole_file_removes_nothing(self):
        self.assertEqual(render.build_rpu_edit_config(0, 100, 100), {"remove": []})

    def test_middle_segment_removes_both_ends(self):
        self.assertEqual(render.build_rpu_edit_config(40, 60, 100),
                         {"remove": ["0-39", "60-99"]})

    def test_last_segment_removes_only_the_head(self):
        self.assertEqual(render.build_rpu_edit_config(60, 100, 100), {"remove": ["0-59"]})


class EditionNameTests(unittest.TestCase):
    def test_tier_is_in_the_name(self):
        n = render.edition_name("Arrival (2016) [2160p].mkv", "PG-13")
        self.assertEqual(n, "Arrival (2016) [2160p] {edition-Filtered PG-13}.mkv")

    def test_two_tiers_are_distinguishable(self):
        a = render.edition_name("A (2016).mkv", "G")
        b = render.edition_name("A (2016).mkv", "PG-13")
        self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main()
