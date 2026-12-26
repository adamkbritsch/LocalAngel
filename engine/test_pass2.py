"""Pass 2's pure planning and selection, asserted without touching a file or an encoder."""

import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest

import cutlist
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


class CutModeTests(unittest.TestCase):
    """V3 (docs/VIDANGEL.md): a cut decision REMOVES frames instead of painting them —
    except `cut+mask`, which rides the same encode pass and whose mask must still be
    painted on the kept fragments. Risk 5: anything anchored in frames that is measured
    against the shipped file must come back SHIFTED by the removed frames."""

    def _sm(self):
        return {"moments": [
            _m("a", "nudity", "X", 10, 20, "black_box"),
            _m("b", "nudity", "X", 30, 40, "cut"),
            _m("c", "nudity", "X", 50, 60, "cut+mask"),
            _m("d", "language", "p", 70, 80, "mute"),
        ]}

    def test_approved_cut_masks_adds_cut_plus_mask_but_not_cuts(self):
        # approved_visual drops "cut" (nothing to paint) and drops "cut+mask" with it —
        # which is why the kept fragment would ship unmasked. The kept list adds only the
        # masked kind: a pure cut has no boxes, and language moments are never masks.
        ids = [m["id"] for m in pass2.approved_cut_masks(self._sm())]
        self.assertEqual(ids, ["a", "c"])

    def test_cut_mute_spans_shifts_by_the_removed_frames(self):
        # RISK 5: removed (100,200), so a mute at (300,400) lands at (200,300) — at
        # 24/1 that is (8.3333, 12.5) s. An implementation that forgets the shift
        # returns (12.5, 16.6667) and mutes a second of footage that still exists.
        kept = cutlist.kept_ranges([(100, 200)], 1000)
        spans = pass2.cut_mute_spans([_m("m", "language", "p", 300, 400, "mute")],
                                     kept, 1000, "24/1")
        self.assertEqual(len(spans), 1)
        self.assertAlmostEqual(spans[0][0], 200 / 24.0, places=6)
        self.assertAlmostEqual(spans[0][1], 300 / 24.0, places=6)

    def test_cut_mute_spans_fully_removed_vanishes_straddling_shrinks(self):
        # removed (100,200): (120,180) has no frames left to mute and vanishes;
        # (150,350) covers 50 removed frames — ONE span, shorter: (100,250).
        kept = cutlist.kept_ranges([(100, 200)], 1000)
        spans = pass2.cut_mute_spans(
            [_m("m1", "language", "p", 120, 180, "mute"),
             _m("m2", "language", "p", 150, 350, "mute")],
            kept, 1000, "24/1")
        self.assertEqual(len(spans), 1)
        self.assertAlmostEqual(spans[0][0], 100 / 24.0, places=6)
        self.assertAlmostEqual(spans[0][1], 250 / 24.0, places=6)

    def test_cut_mute_spans_unparseable_rate_is_empty_not_a_crash(self):
        # Same contract as mute_spans: a rate that does not parse yields no spans, the
        # stage fails downstream loudly rather than shipping the untrimmed tracks.
        spans = pass2.cut_mute_spans([_m("m", "language", "p", 0, 10, "mute")],
                                     [(0, 1000)], 1000, "not-a-rate")
        self.assertEqual(spans, [])


class SampleTests(unittest.TestCase):
    def test_samples_come_from_the_moments_own_observations(self):
        m = _m("a", "nudity", "BUTTOCKS_EXPOSED", 100, 200, "black_box",
               observations=[[100, 0.1, 0.1, 0.2, 0.2], [112, 0.11, 0.1, 0.2, 0.2]])
        self.assertEqual([f for f, _b in pass2.samples_for(m)], [100, 112])

    def test_observations_outside_the_span_are_dropped(self):
        m = _m("a", "nudity", "X", 100, 200, "black_box",
               observations=[[100, 0.1, 0.1, 0.2, 0.2], [300, 0.9, 0.9, 0.05, 0.05]])
        self.assertEqual([f for f, _b in pass2.samples_for(m)], [100])

    def test_two_boxes_on_one_frame_stay_together(self):
        m = _m("a", "nudity", "X", 0, 100, "black_box",
               observations=[[12, 0.1, 0.1, 0.1, 0.1], [12, 0.6, 0.1, 0.1, 0.1]])
        s = pass2.samples_for(m)
        self.assertEqual(len(s), 1)
        self.assertEqual(len(s[0][1]), 2)

    def test_two_subjects_in_one_shot_do_not_share_boxes(self):
        """The bug this field exists to prevent, live-caught 2026-09-23.

        Two moments, same label, same frames, boxes at opposite sides of the picture. The old
        label+span selection handed each moment BOTH boxes, and build_track unioned them into a
        single full-width band — two people a room apart masked as one 3840-pixel rectangle, in a
        file that passed every gate."""
        left = _m("a", "nudity", "FEMALE_BREAST_COVERED", 555, 644, "black_box",
                  observations=[[560, 0.00, 0.52, 0.20, 0.22], [572, 0.01, 0.52, 0.20, 0.22]])
        right = _m("b", "nudity", "FEMALE_BREAST_COVERED", 555, 644, "black_box",
                   observations=[[560, 0.70, 0.49, 0.20, 0.31], [572, 0.71, 0.49, 0.20, 0.31]])
        sm = {"media": {"rate": "24000/1001"}, "moments": [left, right]}
        ta, tb = pass2.build_tracks(sm, 12)
        wa = max(k["w"] for k in ta["keyframes"])
        wb = max(k["w"] for k in tb["keyframes"])
        # 0.20 wide plus 35% padding per side is ~0.34; a union of both subjects would exceed 0.85.
        self.assertLess(wa, 0.45, "left track swallowed the right subject")
        self.assertLess(wb, 0.45, "right track swallowed the left subject")
        # And they must still be on opposite sides.
        self.assertLess(ta["keyframes"][0]["x"], 0.2)
        self.assertGreater(tb["keyframes"][0]["x"], 0.5)

    def test_a_moment_with_no_observations_yields_nothing_rather_than_guessing(self):
        m = _m("a", "nudity", "X", 0, 100, "black_box")
        self.assertEqual(pass2.samples_for(m), [])


class TrackFallbackTests(unittest.TestCase):
    def test_blackout_decision_is_honoured_directly(self):
        t = pass2.track_for(_m("a", "nudity", "X", 10, 20, "blackout"), "24/1", 12)
        self.assertTrue(t["escalated_to_blackout"])
        self.assertEqual(t["keyframes"], [])

    def test_box_with_no_detections_and_no_coarse_box_blacks_out(self):
        # The spec's rule: fall back to blackout where localisation is not real, NEVER to a guess.
        t = pass2.track_for(_m("a", "nudity", "X", 10, 20, "black_box"), "24/1", 12)
        self.assertTrue(t["escalated_to_blackout"])
        self.assertIn("nothing was localised", t["escalation_reason"])

    def test_box_with_no_detections_falls_back_to_its_coarse_box(self):
        m = _m("a", "nudity", "X", 10, 30, "black_box",
               coarse_boxes=[(0.3, 0.3, 0.1, 0.1)], peak_frame=12)
        t = pass2.track_for(m, "24/1", 12)
        self.assertFalse(t["escalated_to_blackout"])
        self.assertTrue(t["keyframes"])

    def test_manual_keyframes_are_never_rebuilt(self):
        edited = {"id": "a", "label": "X", "start_frame": 10, "end_frame": 20,
                  "keyframes": [{"frame": 10, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1,
                                 "manual": True}],
                  "escalated_to_blackout": False}
        sm = {"media": {"rate": "24/1"},
              "moments": [_m("a", "nudity", "X", 10, 20, "black_box", tracks=edited)]}
        out = pass2.build_tracks(sm, 12)
        self.assertEqual(out[0]["keyframes"][0]["x"], 0.5)


class BodyCoverTests(unittest.TestCase):
    """User-dictated 2026-10-06: the whole body is covered, the face is cut out of the cover, and a
    detection is never uncovered by that cut-out."""

    def _moment(self, **kw):
        m = _m("a", "nudity", "FEMALE_BREAST_EXPOSED", 0, 48, "black_box",
               observations=[[12, 0.42, 0.40, 0.06, 0.06], [24, 0.42, 0.41, 0.06, 0.06]],
               bodies=[[12, 0.30, 0.10, 0.30, 0.85], [24, 0.30, 0.11, 0.30, 0.85]],
               faces=[[12, 0.40, 0.12, 0.08, 0.12], [24, 0.40, 0.13, 0.08, 0.12]])
        m.update(kw)
        return m

    def test_the_cover_is_the_body_with_the_face_cut_out_and_the_detection_on_top(self):
        t = pass2.track_for(self._moment(), "24/1", 12)
        k = t["keyframes"][0]
        self.assertGreater(k["w"] * k["h"], 0.25, "the body, not the 6% part box")
        self.assertEqual(len(t["holes"]), 1)
        self.assertEqual(len(t["parts"]), 1)
        self.assertFalse(t["escalated_to_blackout"], "a big body is not a blackout")
        import bodymask
        self.assertFalse(bodymask.paints(t, 18, (0.44, 0.15)), "the face is visible")
        self.assertTrue(bodymask.paints(t, 18, (0.45, 0.43)), "the breast is covered")
        self.assertTrue(bodymask.paints(t, 18, (0.33, 0.8)), "the rest of the body is covered")

    def test_a_blackout_cuts_the_face_out_too(self):
        t = pass2.track_for(self._moment(decision="blackout"), "24/1", 12)
        self.assertTrue(t["escalated_to_blackout"])
        self.assertEqual(len(t["holes"]), 1)

    def test_a_moment_without_bodies_or_faces_is_covered_as_before(self):
        m = self._moment()
        del m["bodies"]
        del m["faces"]
        t = pass2.track_for(m, "24/1", 12)
        self.assertNotIn("holes", t)
        self.assertLess(t["keyframes"][0]["w"], 0.2)

    def test_bodies_and_faces_are_part_of_what_a_render_is_reused_for(self):
        sm = {"moments": [self._moment()]}
        moved = {"moments": [self._moment(faces=[[12, 0.5, 0.12, 0.08, 0.12]])]}
        self.assertNotEqual(pass2.decisions_digest(sm), pass2.decisions_digest(moved))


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


class LoadContractTests(unittest.TestCase):
    """segmap.load returns (map, reason). Unpacking it wrong crashed the driver on the first real
    map it was pointed at — caught 2026-09-23, before any encode had been started."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "m.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, doc):
        with open(self.path, "w") as f:
            json.dump(doc, f)

    def test_a_missing_map_is_an_error_not_a_crash(self):
        out, rep = pass2.run(os.path.join(self.tmp, "nope.json"), "/local/a.mkv")
        self.assertIsNone(out)
        self.assertIn("could not load", rep["error"])

    def test_an_old_schema_is_refused_rather_than_rendered(self):
        self._write({"fingerprint": "x", "schema": segmap.SCHEMA_VERSION + 99, "moments": []})
        out, rep = pass2.run(self.path, "/local/a.mkv")
        self.assertIsNone(out)
        self.assertIn("migrating", rep["error"])

    def test_an_undecided_map_is_refused_before_anything_is_probed(self):
        self._write({"fingerprint": "x", "schema": segmap.SCHEMA_VERSION,
                     "moments": [_m("a", "nudity", "X", 1, 2)]})
        out, rep = pass2.run(self.path, "/local/a.mkv")
        self.assertIsNone(out)
        self.assertIn("undecided", rep["error"])

    def test_a_network_source_is_refused_first_of_all(self):
        out, rep = pass2.run(self.path, "/Volumes/Media/Movies/a.mkv")
        self.assertIsNone(out)
        self.assertIn("copy it local first", rep["error"])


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

    def test_there_is_no_fallback_constant_left_to_collide_with(self):
        """The finding this replaced: a BT.2020/1000-nit master IS the old fallback constant, so a
        caller comparing strings reported "no mastering metadata" about a file that had it (caught
        2026-09-23). It was fixed then with a provenance flag. The flag is gone because the collision
        is gone — with no constant, a non-None return can only have come off the file."""
        self.assertFalse(hasattr(render, "FALLBACK_MASTER_DISPLAY"))
        self.assertEqual(render.mastering_to_x265(self.SD),
                         "G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)")

    def test_probe_reads_frames_not_streams(self):
        cmd = render.build_mastering_probe_command("ffprobe", "/tmp/a.mkv")
        self.assertIn("-show_frames", cmd)
        self.assertIn("%+#1", cmd)
        self.assertNotIn("-show_streams", cmd)


class MasteringMetadataTests(unittest.TestCase):
    """What the shipped file is allowed to claim about how the film was graded.

    THE DEFECT, measured 2026-09-24. A filtered edition is part re-encoded and part copied.
    build_x265_command passed a fabricated 1000-nit BT.2020 mastering display whenever the source had
    none, while copy_segment passes the source bitstream through byte for byte and therefore passed
    nothing. One file, two different claims about its own grade, and which one reached a player first
    depended on whether the film happened to open on a masked moment.

    The decision is CONSISTENT ABSENCE: what the source asserted, the output asserts, and nothing else.
    The alternative of fabricating in both places is not reachable without re-encoding every copy
    segment — a mastering display is an SEI inside the bitstream, so a stream copy cannot be given one —
    and that costs the whole copy optimisation: 0.09 s to copy 1,440 frames of 4K DV against 183 s to
    re-encode them."""

    MD = "G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)"

    def test_a_source_with_no_mastering_display_gets_an_encode_with_none(self):
        """The fix. `--master-display` is now exactly as conditional as `--max-cll` one line below it,
        which had been doing the right thing all along."""
        cmd = render.build_x265_command("x265", "/tmp/rpu.bin", "out.hevc", 72)
        self.assertNotIn("--master-display", cmd)
        self.assertNotIn("--max-cll", cmd)

    def test_a_source_that_has_one_still_carries_it_through(self):
        """Consistent absence is not "drop the metadata". A film that says how it was graded keeps
        saying it, and then the re-encoded segments agree with the copied ones."""
        cmd = render.build_x265_command("x265", "/tmp/rpu.bin", "out.hevc", 72,
                                        master_display=self.MD, max_cll="1000,400")
        self.assertEqual(cmd[cmd.index("--master-display") + 1], self.MD)
        self.assertEqual(cmd[cmd.index("--max-cll") + 1], "1000,400")

    def test_the_colour_signalling_is_NOT_conditional_and_that_is_not_inconsistent(self):
        """Primaries, transfer and matrix describe the pixels this encoder is writing, which are PQ
        BT.2020 because it was told to write them. A mastering display describes the monitor the film was
        graded on, which the pipeline cannot know. Only the second is a claim about the source."""
        cmd = render.build_x265_command("x265", None, "out.hevc", 72)
        for flag, value in (("--colorprim", "bt2020"), ("--transfer", "smpte2084"),
                            ("--colormatrix", "bt2020nc")):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)

    def test_a_probe_failure_is_not_an_absence(self):
        """THE DANGEROUS DIRECTION, and what the deleted fallback did. A probe failure on a film graded
        at 4000 nits used to substitute a 1000-nit block silently, so the shipped file told every display
        to tone-map a grade it had never been given. Two outcomes that looked identical to the caller and
        are not: "read it, there is none" and "could not read it"."""
        md, cll, why = render.source_mastering("/definitely/not/a/file.mkv", ffprobe="/no/such/ffprobe")
        self.assertIsNone(md)
        self.assertIsNone(cll)
        self.assertTrue(why)
        self.assertIn("refusing to guess", why)

    def test_and_pass2_fails_the_stage_on_it_rather_than_rendering(self):
        """A degraded success is the one thing this pipeline does not have. `dvcap.py`'s contract applied
        to colour metadata instead of to the RPU."""
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("master_display, max_cll, md_why = render.source_mastering(source)", src)
        i = src.index("md_why = render.source_mastering")
        self.assertIn('return None, {"error": md_why}', src[i:i + 300])

    def test_a_readable_source_with_no_metadata_at_all_is_a_supported_state(self):
        """Not every HDR10 file carries ST2086. Probing one and finding nothing is an ANSWER, not a
        fault: `why` is empty, the render proceeds, and the output carries none either. The probe really
        runs here — the builder is stubbed, not subprocess — so the empty-side-data parse path is what
        is being tested and not a mock of it."""
        for payload in ('{"frames": [{}]}', '{"frames": []}', '{}'):
            with self._probe_returning(payload):
                md, cll, why = render.source_mastering("/x.mkv")
            self.assertEqual((md, cll, why), (None, None, ""), payload)

    def test_a_readable_source_that_has_both_blocks_returns_both(self):
        """The whole happy path through a real subprocess, in the shape ffprobe actually emits: side
        data on the first FRAME, because the stream entry is empty for HEVC in Matroska in this build."""
        payload = json.dumps({"frames": [{"side_data_list": [
            {"side_data_type": "Mastering display metadata",
             "red_x": "34000/50000", "red_y": "16000/50000",
             "green_x": "13250/50000", "green_y": "34500/50000",
             "blue_x": "7500/50000", "blue_y": "3000/50000",
             "white_point_x": "15635/50000", "white_point_y": "16450/50000",
             "min_luminance": "1/10000", "max_luminance": "10000000/10000"},
            {"side_data_type": "Content light level metadata",
             "max_content": 1000, "max_average": 400}]}]})
        with self._probe_returning(payload):
            md, cll, why = render.source_mastering("/x.mkv")
        self.assertEqual((md, cll, why), (self.MD, "1000,400", ""))

    @contextlib.contextmanager
    def _probe_returning(self, stdout):
        """Stub the COMMAND BUILDER, so subprocess, the JSON parse and the side-data walk all really
        run. Restored on the way out: a test that leaves a module patched breaks the next one."""
        real = render.build_mastering_probe_command
        render.build_mastering_probe_command = lambda ffprobe, path: [
            sys.executable, "-c", "import sys; sys.stdout.write(%r)" % stdout]
        try:
            yield
        finally:
            render.build_mastering_probe_command = real

    def test_the_gate_refuses_an_output_that_invented_a_grade(self):
        """CONSISTENT ABSENCE IS VERIFIED, NOT MERELY CODED — the same shape as expect_dv, for the same
        reason. If the fabrication came back through an x265 default, a mkvmerge flag or a library
        upgrade, the far end catches it and ships nothing."""
        ok, why = self._matches(expect=False, found=self.MD)
        self.assertFalse(ok)
        self.assertIn("asserts a grade nobody measured", why)

    def test_and_refuses_an_output_that_dropped_one_the_source_had(self):
        ok, why = self._matches(expect=True, found=None)
        self.assertFalse(ok)
        self.assertIn("dropped how the film was graded", why)

    def test_and_passes_when_the_two_agree_in_either_direction(self):
        for expect, found in ((True, self.MD), (False, None)):
            ok, note = self._matches(expect=expect, found=found)
            self.assertTrue(ok, (expect, found))
            self.assertTrue(note)

    def test_an_unreadable_output_is_not_a_pass(self):
        """Not being able to read the file you are about to ship is not a pass."""
        ok, why = self._matches(expect=False, found=None, fail="ffprobe died")
        self.assertFalse(ok)
        self.assertIn("cannot verify", why)

    def test_the_check_is_skipped_only_when_the_caller_asks_for_no_opinion(self):
        """None keeps every caller that never read the source's metadata working, and must not be
        confused with False, which is a positive claim that there is none."""
        self.assertEqual(render._mastering_matches("/x.mkv", None, ffprobe="/no/such"), (True, ""))

    def _matches(self, expect, found, fail=""):
        """_mastering_matches with source_mastering stubbed, so nothing here runs ffprobe."""
        real = render.source_mastering
        render.source_mastering = lambda path, ffprobe=None: (found, None, fail)
        try:
            return render._mastering_matches("/x.mkv", expect)
        finally:
            render.source_mastering = real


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



class CopyPlanTests(unittest.TestCase):
    """The copy/encode split. Measured 2026-09-23: copying 1,440 frames of 4K DV took 0.09 s
    against 183 s to re-encode them, and the spliced file verified at 1,460/1,460 frames with
    1,460/1,460 RPU frames and DV 8.1 present."""

    KF = list(range(0, 1464, 24))          # keyframe every 24 frames, as measured on a real file
    CUTS = list(range(100, 1460, 100))

    def _plan(self, spans, **kw):
        return pass2.plan_render(spans, kw.pop("kf", self.KF), self.CUTS, 1460, "24000/1001",
                                 kw.pop("seg", 300), **kw)

    def test_plan_tiles_the_film_with_no_gap_or_overlap(self):
        plan = self._plan([(555, 644), (738, 912)])
        self.assertEqual(plan[0][1], 0)
        self.assertEqual(plan[-1][2], 1460)
        for (_k, _a, b), (_k2, c, _d) in zip(plan, plan[1:]):
            self.assertEqual(b, c)

    def test_every_copy_region_begins_at_a_source_keyframe(self):
        """The one hard requirement. ffmpeg copies from the keyframe at or before the seek, so a
        copy starting off a keyframe yields a valid file of the WRONG LENGTH (measured: 1,004
        frames where 980 were asked for)."""
        for spans in ([(555, 644)], [(0, 30)], [(1450, 1460)], [(100, 200), (900, 1000)]):
            for kind, a, _b in self._plan(spans):
                if kind == "copy":
                    self.assertIn(a, self.KF, "copy starting at %d is not a keyframe" % a)

    def test_every_masked_frame_lands_inside_an_encode_region(self):
        spans = [(555, 644), (738, 912)]
        plan = self._plan(spans)
        encoded = set()
        for kind, a, b in plan:
            if kind == "encode":
                encoded.update(range(a, b))
        for lo, hi in spans:
            for f in range(lo, hi):
                self.assertIn(f, encoded, "masked frame %d would have been copied" % f)

    def test_no_masks_means_the_whole_film_is_copied(self):
        self.assertEqual(self._plan([]), [("copy", 0, 1460)])

    def test_a_mask_at_frame_zero_still_plans(self):
        plan = self._plan([(0, 10)])
        self.assertEqual(plan[0][0], "encode")
        self.assertEqual(plan[0][1], 0)

    def test_a_mask_at_the_very_end_reaches_the_last_frame(self):
        plan = self._plan([(1455, 1460)])
        self.assertEqual(plan[-1], ("encode", 1440, 1460))

    def test_overlapping_expansions_merge_into_one_region(self):
        # Two masks 12 frames apart share a keyframe interval and must not produce a zero-length
        # copy between them.
        plan = self._plan([(100, 110), (115, 130)])
        self.assertFalse(any(b <= a for _k, a, b in plan))
        self.assertEqual(len([1 for k, _a, _b in plan if k == "encode"]), 1)

    def test_no_keyframes_falls_back_to_encoding_everything(self):
        self.assertEqual(self._plan([(100, 200)], kf=[]), [("encode", 0, 1460)])

    def test_a_first_keyframe_that_is_not_frame_zero_falls_back(self):
        # The head could not be copied, and half-copying is not worth the special case.
        self.assertEqual(self._plan([(100, 200)], kf=[12, 36, 60]), [("encode", 0, 1460)])

    def test_allow_copy_false_encodes_everything(self):
        self.assertEqual(self._plan([(100, 200)], allow_copy=False), [("encode", 0, 1460)])

    def test_a_long_encode_region_is_split_for_resume(self):
        plan = pass2.plan_render([(0, 1460)], self.KF, self.CUTS, 1460, "24000/1001", 10)
        self.assertGreater(len([1 for k, _a, _b in plan if k == "encode"]), 2)
        self.assertEqual(sum(b - a for _k, a, b in plan), 1460)

    def test_copy_frames_planned_counts_only_copies(self):
        plan = self._plan([(555, 644), (738, 912)])
        self.assertEqual(pass2.copy_frames_planned(plan),
                         sum(b - a for k, a, b in plan if k == "copy"))
        self.assertGreater(pass2.copy_frames_planned(plan), 1000)

    def test_the_plan_is_part_of_the_resume_identity(self):
        """seg0007 under one split is a different frame range than under another. Reusing files
        across a plan change would splice two renders and every frame-count gate would still pass."""
        sm = {"fingerprint": "x", "tier": "PG", "moments": []}
        a = pass2.manifest_identity(sm, 1460, 1460, [("copy", 0, 1460)])
        b = pass2.manifest_identity(sm, 1460, 1460, [("encode", 0, 1460)])
        self.assertNotEqual(a, b)


class CopySeekTests(unittest.TestCase):
    def test_a_copy_seeks_AFTER_the_keyframe_not_before_it(self):
        """The one place the shared midpoint rule inverts. A decode seek wants a time inside
        (pts(k-1), pts(k)]; a copy seek wants [pts(k), pts(next keyframe)). Measured: the decode
        midpoint started the copy 24 frames early and produced a valid file of the wrong length."""
        import timing
        rate = "24000/1001"
        exact = 480 * 1001 / 24000.0
        self.assertLess(timing.seek_seconds(480, rate), exact)
        self.assertGreater(timing.copy_seek_seconds(480, rate), exact)

    def test_the_copy_seek_stays_inside_the_keyframe_interval(self):
        import timing
        rate, kf, nxt = "24000/1001", 480, 504
        t = timing.copy_seek_seconds(kf, rate)
        self.assertGreaterEqual(t, kf * 1001 / 24000.0)
        self.assertLess(t, nxt * 1001 / 24000.0)

    def test_frame_zero_needs_no_seek_at_all(self):
        import inspect
        self.assertIn("if a > 0 else None", inspect.getsource(pass2.copy_segment))

    def test_the_copy_command_decodes_nothing(self):
        cmd = render.build_seg_copy_command("ffmpeg", "in.mkv", 20.04, 980, "out.hevc")
        self.assertEqual(cmd[cmd.index("-c") + 1], "copy")
        self.assertNotIn("-vf", cmd)
        self.assertNotIn("-pix_fmt", cmd)
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "980")



class CleanupOrderTests(unittest.TestCase):
    def test_intermediates_are_released_only_after_the_gate(self):
        """The segments are the resumable work until the output is verified, and about twice the
        source's size afterwards. Deleting them before the gate would mean a failed verify had
        nothing to resume from; keeping them after would fill the disk on film three of five."""
        import inspect
        src = inspect.getsource(pass2.run)
        gate = src.index("render.verify_output")
        wipe = src.index("shutil.rmtree(segdir")
        self.assertLess(gate, wipe, "cleanup must come after the ship gate")
        # And the rejection path unlinks the output rather than keeping a bad file.
        self.assertIn("os.unlink(out_path)", src)



class DvAllowListTests(unittest.TestCase):
    """The ship gate used to verify what x265 was TOLD, not what the source was. A gate that
    verifies its own instruction verifies nothing."""

    def test_8_1_is_the_only_acceptable_profile_8(self):
        import probe
        self.assertTrue(probe.maskable_verdict(8, 1, "smpte2084")[0])
        for compat in (0, 2, 4, 6):
            ok, why = probe.maskable_verdict(8, compat, "smpte2084")
            self.assertFalse(ok, "profile 8 compat %d must be refused" % compat)
            self.assertIn("not 8.1", why)

    def test_profile_7_converts(self):
        import probe
        ok, why = probe.maskable_verdict(7, 6, "smpte2084")
        self.assertTrue(ok)
        self.assertIn("converts to 8.1", why)

    def test_hlg_and_sdr_bases_are_refused_not_re_tagged(self):
        """8.4's base is HLG. build_x265_command hardcodes --transfer smpte2084, so shipping it
        would be a whole-film tone-curve error with correctly placed black boxes."""
        import probe
        self.assertFalse(probe.maskable_verdict(8, 4, "arib-std-b67")[0])
        self.assertFalse(probe.maskable_verdict(8, 2, "bt709")[0])

    def test_profile_5_is_still_refused_for_its_own_reason(self):
        import probe
        ok, why = probe.maskable_verdict(5, 0, "smpte2084")
        self.assertFalse(ok)
        self.assertIn("black would not be black".replace("black would not be black",
                                                         "black rectangle would not be black"), why)

    def test_unlisted_profiles_are_refused(self):
        import probe
        for prof in (4, 9, 10):
            self.assertFalse(probe.maskable_verdict(prof, 1, "smpte2084")[0])

    def test_a_non_pq_transfer_is_refused_even_at_8_1(self):
        """The hardcoded colour flags in build_x265_command become a CHECKED assumption here."""
        import probe
        ok, why = probe.maskable_verdict(8, 1, "arib-std-b67")
        self.assertFalse(ok)
        self.assertIn("smpte2084", why)

    def test_an_HDR10_source_with_no_dolby_vision_is_ACCEPTED(self):
        """This test asserted the refusal, and the refusal was wrong. It confused an ABSENT
        enhancement layer with an unusable one: a library is not uniformly Dolby Vision, and an
        HDR10 file has no RPU to carry and needs none — its grade lives in the mastering-display
        and MaxCLL metadata the encoder already carries through. The Herogasm episode, 3840x1600
        HDR10 with no DV, was refused outright by this rule."""
        import probe
        ok, why = probe.maskable_verdict(None, None, "smpte2084")
        self.assertTrue(ok, why)
        self.assertIn("HDR10", why)

    def test_a_source_whose_curve_is_not_PQ_is_still_refused(self):
        """For exactly the reason Profile 8.4 is: build_x265_command hardcodes
        `--transfer smpte2084 --colorprim bt2020`, so shipping HLG or SDR would declare the wrong
        tone curve over correctly placed boxes."""
        import probe
        for tx in ("arib-std-b67", "bt709", "bt2020-10"):
            self.assertFalse(probe.maskable_verdict(None, None, tx)[0], tx)

    def test_an_unknown_curve_is_refused_rather_than_guessed(self):
        import probe
        self.assertFalse(probe.maskable_verdict(None, None, None)[0])
        self.assertFalse(probe.maskable_verdict(None, None, "")[0])

    def test_the_encoder_omits_both_dolby_vision_flags_without_an_rpu(self):
        """Passing the profile with no RPU would ship a file that CLAIMS Dolby Vision and carries
        none, which is worse than either.

        The --master-display assertion that used to be on this test has moved to
        MasteringMetadataTests, because the answer changed: it is now omitted too, on exactly the
        argument in this docstring."""
        import render
        cmd = render.build_x265_command("x265", None, "out.hevc", 72)
        self.assertNotIn("--dolby-vision-profile", cmd)
        self.assertNotIn("--dolby-vision-rpu", cmd)
        self.assertIn("smpte2084", cmd)

    def test_the_encoder_still_carries_them_with_an_rpu(self):
        import render
        cmd = render.build_x265_command("x265", "/tmp/rpu.bin", "out.hevc", 72)
        self.assertIn("--dolby-vision-rpu", cmd)
        self.assertEqual(cmd[cmd.index("--dolby-vision-rpu") + 1], "/tmp/rpu.bin")

    def test_versions_is_the_single_source_of_truth(self):
        import probe
        import versions
        self.assertIs(probe.DV_SUPPORTED, versions.DV_PROFILES_SUPPORTED)
        self.assertIs(probe.DV_REFUSED, versions.DV_PROFILES_REFUSED)


class RpuCacheTests(unittest.TestCase):
    def test_the_scratch_directory_is_keyed_by_fingerprint(self):
        """It used to be one directory for every film, so film B reused film A's rpu.bin whenever A
        had left one behind — and the only thing between that and a shipped file was an equal frame
        count, which two episodes or a film and its extended cut can easily have."""
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn('os.path.join(SCRATCH, "pass2", sm["fingerprint"])', src)

    def test_an_rpu_is_only_reused_when_its_sidecar_matches(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("rpu.json", src)
        self.assertIn("have_meta != want_meta", src)
        self.assertIn("os.unlink(rpu)", src)


class AudioGateTests(unittest.TestCase):
    """Built against real muxed files, because the whole point is that an exit code of 0 lies."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        import versions
        cls.tmp = tempfile.mkdtemp()
        cls.ok_path = os.path.join(cls.tmp, "full.mkv")
        cls.short_path = os.path.join(cls.tmp, "short.mkv")
        cls.silent_path = os.path.join(cls.tmp, "silent.mkv")
        def make(path, audio_seconds):
            cmd = [versions.FFMPEG, "-nostdin", "-v", "error", "-y",
                   "-f", "lavfi", "-i", "color=c=black:s=64x64:r=24:d=10"]
            if audio_seconds is not None:
                cmd += ["-f", "lavfi", "-i",
                        "sine=frequency=440:duration=%s" % audio_seconds, "-c:a", "eac3"]
            else:
                cmd += ["-an"]
            cmd += ["-c:v", "libx264", path]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or "").strip()[:200])

        cls.made, cls.why = True, ""
        try:
            make(cls.ok_path, 10)
            make(cls.short_path, 6)
            make(cls.silent_path, None)
        except Exception as e:
            cls.made, cls.why = False, "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if not self.made:
            self.fail("could not build the audio fixtures: %s" % self.why)

    def test_a_matching_track_passes(self):
        ok, why = render.verify_audio(self.ok_path, 10.0, 1)
        self.assertTrue(ok, why)

    def test_a_track_that_stops_early_is_rejected(self):
        """The exact failure: an encode exits 0 having written a track that ends before the picture,
        mkvmerge warns and exits 1, and nothing looked at the audio."""
        ok, why = render.verify_audio(self.short_path, 10.0, 1)
        self.assertFalse(ok)
        self.assertIn("content is missing", why)

    def test_a_missing_track_is_rejected(self):
        ok, why = render.verify_audio(self.silent_path, 10.0, 1)
        self.assertFalse(ok)
        self.assertIn("audio track", why)

    def test_an_extra_track_is_rejected_because_one_unfiltered_track_is_a_hole(self):
        ok, why = render.verify_audio(self.ok_path, 10.0, 0)
        self.assertFalse(ok)
        self.assertIn("none should be here", why)

    def test_tolerance_allows_framing_but_not_content(self):
        self.assertGreater(render.AUDIO_TOLERANCE_S, 0.032, "one E-AC3 frame is 32 ms")
        self.assertLess(render.AUDIO_TOLERANCE_S, 0.2)

    def test_the_encoded_track_is_gated_before_the_mux(self):
        import inspect
        src = inspect.getsource(pass2.run)
        enc = src.index("audio encode failed")
        gate = src.index("refusing to mux")
        mux = src.index("build_mux_command")
        self.assertLess(enc, gate)
        self.assertLess(gate, mux, "the duration gate must precede the mux, not follow it")

    def test_mkvmerge_warnings_are_recorded_not_swallowed(self):
        import inspect
        self.assertIn("mux_warnings", inspect.getsource(pass2.run))

    def test_a_late_starting_source_track_is_refused_not_shifted(self):
        import render
        ok, why = render.audio_preflight([{"start_time": "3.000000"}], 0)
        self.assertFalse(ok)
        self.assertIn("slides every mute by it", why)
        self.assertTrue(render.audio_preflight([{"start_time": "0.000000"}], 0)[0])

    def test_the_audio_preconditions_run_before_the_encode_not_after_it(self):
        """They used to sit beside the audio stage, which is after every segment.

        So a film that could never be muxed was refused only once hours of x265 had been spent on
        it — and the start-offset check was unreachable anyway, because the duration gate above it
        returned first on the same film."""
        import inspect
        src = inspect.getsource(pass2.run)
        pre = src.index("render.audio_preflight")
        enc = src.index("encode_segment(")
        rpu = src.index("build_rpu_extract_command")
        self.assertLess(pre, rpu, "the audio precondition must precede the RPU extract")
        self.assertLess(pre, enc, "the audio precondition must precede any segment encode")

    def test_the_duration_gate_says_which_direction_the_mismatch_went(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("runs past the end of", src)
        self.assertIn("does not cover", src)

    def test_the_output_audio_gate_runs_and_can_reject(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("render.verify_audio", src)

    def test_every_output_gate_deletes_the_file_rather_than_leaving_a_bad_one(self):
        """Counted rather than named because the guarantee is about ALL of them: there is no
        uncapped fallback here, so each gate must ship nothing. A gate added without the unlink
        would leave a rejected film on disk looking exactly like an accepted one."""
        import inspect
        src = inspect.getsource(pass2.run)
        # Scoped to "output rejected", not to every "shipped nothing": the RPU frame-count check
        # also ships nothing, but it fires BEFORE the output file exists, so there is correctly
        # nothing for it to delete.
        rejections = src.count('"output rejected: %s (shipped nothing)"')
        self.assertEqual(src.count("os.unlink(out_path)"), rejections)
        self.assertGreaterEqual(rejections, 3)

    def test_the_mask_gate_is_the_only_one_that_looks_at_pixels(self):
        """Frames, RPUs and audio seconds all pass perfectly on a file where the black rectangles
        landed in the wrong place, or where the filter chain was dropped and the render is just the
        source re-encoded — the counts do not change when the picture does."""
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("maskqc.check", src)
        self.assertLess(src.index("maskqc.check"), src.index("reclaim the intermediates"))


class MuteSelectorTests(unittest.TestCase):
    def test_a_mute_on_a_nudity_moment_is_not_rendered_as_an_audio_mute(self):
        """Live-caught: approved_visual filtered on category and approved_mutes did not, so a mute
        written onto a nudity moment silenced 16.7 s of dialogue and left the nudity visible."""
        sm = {"moments": [_m("a", "nudity", "FEMALE_BREAST_EXPOSED", 1000, 1400, "mute")]}
        self.assertEqual(pass2.approved_visual(sm), [])
        self.assertEqual(pass2.approved_mutes(sm), [])
        self.assertEqual(pass2.mute_spans(pass2.approved_mutes(sm), "24000/1001"), [])

    def test_a_black_box_on_a_language_moment_is_inert_and_caught(self):
        sm = {"tier": "PG", "moments": [_m("a", "language", "profanity", 10, 20, "black_box")]}
        self.assertEqual(pass2.approved_visual(sm), [])
        self.assertEqual(pass2.approved_mutes(sm), [])
        ok, why = segmap.ready_for_pass2(sm)
        self.assertFalse(ok, "an inert decision must not satisfy the gate")
        self.assertIn("renders nothing", why)


class ShipAndResumeTests(unittest.TestCase):
    """Review of the 2026-10-07 transfer port."""

    def test_the_runs_report_is_never_rebound(self):
        """The port rebound `report` to a TransferReport, so every successful upload crashed at
        report["stages"]["upload"] and a shipped film was marked failed."""
        import ast
        import inspect
        import textwrap
        for fn in (pass2.run, pass2._ship):
            tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            binds = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)
                     for t in n.targets if isinstance(t, ast.Name) and t.id == "report"]
            self.assertLessEqual(len(binds), 1, fn.__name__)

    def test_a_gated_edition_is_reused_only_for_the_same_source_and_decisions(self):
        d = tempfile.mkdtemp()
        out = os.path.join(d, "Film {edition-Filtered PG}.mkv")
        with open(out, "wb") as f:
            f.write(b"edition")
        sm = {"tier": "PG", "moments": [{"id": "m1", "decision": "black_box", "start_frame": 0,
                                         "end_frame": 10}]}
        dig = pass2.render_digest(sm)
        pass2.mark_verified(out, "fp1", dig, "frames ok")
        self.assertEqual(pass2.verified_output(out, "fp1", dig)["verify"], "frames ok")
        self.assertIsNone(pass2.verified_output(out, "fp2", dig), "another source")
        sm["moments"][0]["decision"] = "blackout"
        self.assertIsNone(pass2.verified_output(out, "fp1", pass2.render_digest(sm)), "new decisions")
        with open(out, "ab") as f:
            f.write(b"x")
        self.assertIsNone(pass2.verified_output(out, "fp1", dig), "a file that changed")

    def test_a_state_change_does_not_invalidate_the_edition(self):
        sm = {"tier": "PG", "state": "pass2_running", "moments": [{"id": "m1", "decision": "skip"}]}
        a = pass2.render_digest(sm)
        sm["state"] = "pass2_queued"
        sm["moments"][0]["note"] = "checked"
        self.assertEqual(pass2.render_digest(sm), a)

    def test_the_mux_is_deterministic(self):
        import render
        cmd = render.build_mux_command("mkvmerge", "v.hevc", "a.eac3", "out.mkv", seed="abc123")
        self.assertEqual(cmd[3:5], ["--deterministic", "abc123"])
        self.assertIn("seed=render_digest(sm)", __import__("inspect").getsource(pass2.run))


if __name__ == "__main__":
    unittest.main()


class PairedMuteTests(unittest.TestCase):
    """Adam asked for both halves and only the first was wired: "pair audio and video in such a way
    that it can mute things that are happening that are also blocked out ... it won't mute every gun
    shot, only ones that cause visual harm", and in the same breath "don't mute anything based
    purely on audio that's not a language thing". engine/pairing.py implemented exactly that and
    nothing in the renderer called it, so a covered sex scene shipped with its sound intact."""

    def _sm(self, moments):
        return {"moments": moments, "media": {"rate": "24000/1001", "total_frames": 5000}}

    def _track(self, mid, a, b, w=0.95, h=0.95):
        return {"id": mid, "start_frame": a, "end_frame": b,
                "keyframes": [{"frame": a, "x": 0.02, "y": 0.02, "w": w, "h": h}]}

    def test_a_sex_scene_under_an_approved_mask_earns_a_whole_span_mute(self):
        m = _m("s1", "sexual", None, 1000, 1400, "blackout")
        spans, notes = pass2.paired_mute_spans(self._sm([m]), [self._track("s1", 1000, 1400)],
                                               "24000/1001")
        self.assertTrue(spans)
        self.assertEqual((spans[0]["start_frame"], spans[0]["end_frame"]), (1000, 1400))
        self.assertTrue(notes)

    def test_a_small_box_earns_nothing(self):
        """The rule is that the mask has to cover most of the picture. A box over one subject is
        not a reason to silence the room."""
        m = _m("n1", "nudity", "FEMALE_BREAST_EXPOSED", 1000, 1400, "black_box")
        spans, _ = pass2.paired_mute_spans(self._sm([m]),
                                           [self._track("n1", 1000, 1400, w=0.2, h=0.2)],
                                           "24000/1001")
        self.assertEqual(spans, [])

    def test_an_UNAPPROVED_moment_earns_nothing(self):
        m = _m("s1", "sexual", None, 1000, 1400, "pending")
        spans, _ = pass2.paired_mute_spans(self._sm([m]), [self._track("s1", 1000, 1400)],
                                           "24000/1001")
        self.assertEqual(spans, [])

    def test_a_moment_with_no_track_is_skipped_rather_than_guessed(self):
        m = _m("s1", "sexual", None, 1000, 1400, "blackout")
        spans, _ = pass2.paired_mute_spans(self._sm([m]), [], "24000/1001")
        self.assertEqual(spans, [])

    def test_paired_spans_merge_through_the_SAME_span_builder_as_language(self):
        """Two ways to turn a decision into a silence is two places for them to disagree, and the
        audio duration gate would catch neither."""
        m = _m("s1", "sexual", None, 100, 200, "blackout")
        paired, _ = pass2.paired_mute_spans(self._sm([m]), [self._track("s1", 100, 200)],
                                            "24000/1001")
        lang = _m("L1", "language", "profanity", 300, 340, "mute")
        spans = pass2.mute_spans(paired + [lang], "24000/1001")
        self.assertEqual(len(spans), 2)
        self.assertLess(spans[0][0], spans[1][0])

    def test_the_renderer_asks_for_paired_mutes_at_all(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("paired_mute_spans", src)
        self.assertLess(src.index("paired_mute_spans"), src.index("build_audio_command"))


class PerSpeakerMuteTests(unittest.TestCase):
    """"All mutes should be speaker based, no mute should mute every single speaker, just the source
    that the sound comes from." build_audio_command had supported channel_mutes since the day it was
    written; pass2 called it without them, so every mute took the whole mix."""

    def test_the_renderer_asks_for_channel_mutes_at_all(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("dialogue_channels", src)
        self.assertIn("channel_mutes=channel_mutes", src)

    def test_a_surround_mix_mutes_only_the_centre(self):
        import channels
        for layout, n in (("5.1(side)", 6), ("7.1", 8), ("5.1", 6)):
            targets, isolated, _note = channels.dialogue_channels(layout, n)
            self.assertEqual(targets, ("FC",), layout)
            self.assertTrue(isolated, layout)

    def test_stereo_cannot_isolate_and_says_so(self):
        """A stereo film loses its music under a dialogue mute, and the caller records that rather
        than discovering it later."""
        import channels
        targets, isolated, note = channels.dialogue_channels("stereo", 2)
        self.assertEqual(targets, ("FL", "FR"))
        self.assertFalse(isolated)
        self.assertIn("no centre channel", note)

    def test_an_unknown_layout_falls_back_rather_than_muting_nothing(self):
        """A mute that does not happen is worse than one that takes the music with it — but the
        fallback is reported, because Adam asked for the opposite and is entitled to know."""
        import channels
        targets, isolated, note = channels.dialogue_channels(None, None)
        self.assertEqual(targets, ())
        self.assertIn("cannot mute by speaker", note)
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("falling back to muting the whole mix", src)

    def test_the_report_records_which_speakers_were_silenced(self):
        import inspect
        self.assertIn("audio_channels", inspect.getsource(pass2.run))
