"""Pass 2's pure planning and selection, asserted without touching a file or an encoder."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import cutlist
import pass2
import render
import segmap
import spoken
import timing


def _whole_run():
    """run()'s source with finish() (every check, the reclaiming, the sending) standing where a
    fresh render hands over to it: the order things happen in, as one text."""
    import inspect
    before, after = inspect.getsource(pass2.run).rsplit("finish(", 1)
    return before + inspect.getsource(pass2.finish) + after


def _m(mid, category, label, a, b, decision="pending", **kw):
    d = {"id": mid, "category": category, "label": label, "start_frame": a, "end_frame": b,
         "shot_id": 0, "severity": 3, "confidence": 0.8, "bucket": "review",
         "decision": decision, "coarse_boxes": [], "also": []}
    d.update(kw)
    return d


class SelectionTests(unittest.TestCase):
    def test_only_mask_decisions_are_rendered(self):
        sm = {"moments": [
            _m("a", "nudity", "X", 10, 20, "blackout+mute"),
            _m("b", "nudity", "X", 30, 40, "blackout"),
            _m("c", "nudity", "X", 50, 60, "doesnt_count"),
            _m("d", "nudity", "X", 70, 80, "black_box"),     # retired: a map is modernised on load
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


class KeyframeIndexTests(unittest.TestCase):
    """The keyframe index is kept beside the segments (2026-12-27: six minutes of reading a
    44 GB file, asked again at every re-render of the same bytes)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, pass2.KEYFRAMES_NAME)
        self.sm = {"fingerprint": "47400494055-98d3"}
        self.id = pass2.keyframes_identity(self.sm, "24000/1001", "1/1000", 0)

    def test_what_was_saved_is_read_back_for_the_same_file(self):
        self.assertTrue(pass2.save_keyframes(self.path, self.id, [0, 24, 250, 9001]))
        self.assertEqual(pass2.load_keyframes(self.path, self.id), [0, 24, 250, 9001])
        self.assertFalse(os.path.exists(self.path + ".part"))

    def test_another_file_or_another_clock_does_not_get_it(self):
        pass2.save_keyframes(self.path, self.id, [0, 24])
        for sm, rate, tb, start in (({"fingerprint": "1-other"}, "24000/1001", "1/1000", 0),
                                    (self.sm, "25/1", "1/1000", 0),
                                    (self.sm, "24000/1001", "1/90000", 0),
                                    (self.sm, "24000/1001", "1/1000", 42)):
            other = pass2.keyframes_identity(sm, rate, tb, start)
            self.assertIsNone(pass2.load_keyframes(self.path, other), other)

    def test_an_index_from_before_open_keyframes_were_left_out_is_not_used(self):
        older = {k: v for k, v in self.id.items() if k != "joinable"}
        self.assertNotEqual(older, self.id)
        pass2.save_keyframes(self.path, older, [0, 24])
        self.assertIsNone(pass2.load_keyframes(self.path, self.id))

    def test_a_file_with_no_fingerprint_keeps_and_gets_nothing(self):
        nobody = pass2.keyframes_identity({}, "24000/1001", "1/1000", 0)
        self.assertFalse(pass2.save_keyframes(self.path, nobody, [0, 24]))
        with open(self.path, "w") as f:
            json.dump({"identity": nobody, "keyframes": [0, 24]}, f)
        self.assertIsNone(pass2.load_keyframes(self.path, nobody))

    def test_a_scan_that_found_nothing_is_not_kept(self):
        """[] means the scan failed (probe.keyframes); kept, every later render would re-encode
        the whole film."""
        self.assertFalse(pass2.save_keyframes(self.path, self.id, []))
        self.assertFalse(os.path.exists(self.path))

    def test_what_is_not_a_list_of_frame_numbers_is_scanned_again(self):
        for junk in ("{not json", json.dumps([0, 24]), json.dumps({"identity": self.id}),
                     json.dumps({"identity": self.id, "keyframes": []}),
                     json.dumps({"identity": self.id, "keyframes": [0, "24"]}),
                     json.dumps({"identity": self.id, "keyframes": [0, 24.5]}),
                     json.dumps({"identity": self.id, "keyframes": [0, -3]}),
                     json.dumps({"identity": self.id, "keyframes": [0, True]})):
            with open(self.path, "w") as f:
                f.write(junk)
            self.assertIsNone(pass2.load_keyframes(self.path, self.id), junk)
        self.assertIsNone(pass2.load_keyframes(os.path.join(self.tmp, "nope.json"), self.id))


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
            _m("a", "nudity", "X", 10, 20, "blackout"),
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


class WholeScreenTests(unittest.TestCase):
    """User-dictated 2026-12-27: "get rid of any selective 'black out' settings ... it should
    just be muted fully and blacked out, or just blacked out". Every approved picture moment is
    the whole screen for its span: no box, no body cover, no face cut out of the black."""

    def _moment(self, decision="blackout", **kw):
        m = _m("a", "nudity", "FEMALE_BREAST_EXPOSED", 0, 48, decision,
               observations=[[12, 0.42, 0.40, 0.06, 0.06], [24, 0.42, 0.41, 0.06, 0.06]],
               bodies=[[12, 0.30, 0.10, 0.30, 0.85]], faces=[[12, 0.40, 0.12, 0.08, 0.12]],
               coarse_boxes=[(0.3, 0.3, 0.1, 0.1)])
        m.update(kw)
        return m

    def test_a_moment_is_the_whole_screen_whatever_was_detected_in_it(self):
        for decision in ("blackout", "blackout+mute"):
            t = pass2.track_for(self._moment(decision), "24/1", 12)
            self.assertTrue(t["escalated_to_blackout"])
            self.assertEqual(t["keyframes"], [])
            self.assertEqual((t["start_frame"], t["end_frame"]), (0, 48))
            for partial in ("holes", "parts", "cores"):
                self.assertNotIn(partial, t, "no face hole and no part box: the WHOLE screen")

    def test_a_hand_drawn_box_from_an_older_review_is_not_honoured(self):
        edited = {"id": "a", "label": "X", "start_frame": 0, "end_frame": 48,
                  "keyframes": [{"frame": 10, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1,
                                 "manual": True}], "escalated_to_blackout": False}
        sm = {"media": {"rate": "24/1"}, "moments": [self._moment(tracks=edited)]}
        out = pass2.build_tracks(sm, 12)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["escalated_to_blackout"])
        self.assertEqual(out[0]["keyframes"], [])

    def test_only_approved_picture_moments_get_a_track(self):
        sm = {"media": {"rate": "24/1"},
              "moments": [self._moment("doesnt_count"), self._moment("pending"),
                          _m("L", "language", "profanity", 5, 9, "mute")]}
        self.assertEqual(pass2.build_tracks(sm, 12), [])


class BoxTests(unittest.TestCase):
    """A box that goes with a word that is seen (2026-12-29). It is no black screen: nothing is swapped, no reason is written,
    and the only thing that changes is what is painted on which frame."""

    BOX = _m("w", "seen", "Writing", 100, 103, "box", boxes=[[[0, 0, 10, 10]], [[2, 0, 12, 10]], [[4, 0, 14, 10], [50, 50, 60, 60]]])

    def test_it_is_painted_and_never_a_black_screen(self):
        sm = {"media": {"rate": "24/1"}, "moments": [self.BOX, _m("a", "nudity", "X", 10, 20, "blackout")]}
        self.assertEqual([m["id"] for m in pass2.approved_visual(sm)], ["a"])
        self.assertEqual([t["id"] for t in pass2.build_tracks(sm, 12)], ["a"])
        self.assertEqual(pass2.boxes_by_frame(sm), {100: [(0, 0, 10, 10)], 101: [(2, 0, 12, 10)],
                                                    102: [(4, 0, 14, 10), (50, 50, 60, 60)]})

    def test_one_that_was_left_in_or_not_decided_paints_nothing(self):
        for decision in ("doesnt_count", "pending", "blackout"):
            self.assertEqual(pass2.boxes_by_frame({"moments": [dict(self.BOX, decision=decision)]}), {}, decision)
        self.assertEqual(pass2.boxes_by_frame({"moments": [dict(self.BOX, category="nudity")]}), {}, "only for a word")

    def test_two_words_on_one_frame_each_have_theirs(self):
        other = _m("v", "seen", "Writing", 102, 104, "box", boxes=[[[80, 80, 90, 90]]] * 2)
        got = pass2.boxes_by_frame({"moments": [self.BOX, other]})
        self.assertEqual(got[102], [(4, 0, 14, 10), (50, 50, 60, 60), (80, 80, 90, 90)])
        self.assertEqual(got[103], [(80, 80, 90, 90)])

    def test_its_frames_are_encoded_like_those_of_a_black_screen(self):
        """A copied stretch is the film's own packets: nothing can be painted there."""
        sm = {"media": {"rate": "24/1"}, "moments": [self.BOX, _m("a", "nudity", "X", 90, 101, "blackout")]}
        self.assertEqual(pass2.touched_spans(sm, pass2.build_tracks(sm, 12)), [(90, 103)])
        self.assertEqual(pass2.touched_spans({"moments": []}, []), [])

    def test_a_piece_is_given_its_own_boxes_by_its_own_count(self):
        boxes = pass2.boxes_by_frame({"moments": [self.BOX]})
        self.assertEqual(pass2.boxes_within(boxes, 101, 200), {0: [(2, 0, 12, 10)], 1: [(4, 0, 14, 10), (50, 50, 60, 60)]})
        self.assertEqual(pass2.boxes_within(boxes, 0, 100), {})

    def test_a_box_that_moved_is_another_picture_and_a_film_without_one_is_the_edition_it_was(self):
        one = {"tier": "G", "moments": [self.BOX]}
        moved = {"tier": "G", "moments": [dict(self.BOX, boxes=[[[2, 0, 12, 10]]] * 3)]}
        for of in (pass2.decisions_digest, pass2.render_digest):
            self.assertNotEqual(of(one), of(moved))
        plain = {"tier": "G", "moments": [_m("a", "nudity", "X", 10, 20, "blackout", vidangel={"tags": [1]})]}
        # The first read off the code as it was before there were boxes; and nothing about them is in what a film without
        # one is known by, so none is made again for want of them.
        self.assertEqual(pass2.decisions_digest(plain), "6bbdf00fded5d2e6")
        with mock.patch.object(pass2.json, "dumps", wraps=json.dumps) as told:
            pass2.render_digest(plain)
        self.assertEqual(told.call_count, 1)
        self.assertNotIn("'boxes'", str(told.call_args_list))


class DigestTests(unittest.TestCase):
    def _sm(self, **kw):
        m = _m("a", "nudity", "X", 10, 20, "blackout")
        m.update(kw)
        return {"moments": [m]}

    def test_same_decisions_same_digest(self):
        self.assertEqual(pass2.decisions_digest(self._sm()),
                         pass2.decisions_digest(self._sm()))

    def test_changing_a_decision_changes_the_digest(self):
        self.assertNotEqual(pass2.decisions_digest(self._sm()),
                            pass2.decisions_digest(self._sm(decision="doesnt_count")))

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

    def test_a_muted_word_is_no_part_of_the_picture(self):
        """One more, heard in the finished sound, must not encode the film again. A word that takes
        the picture with it does."""
        word = _m("w", "language", "profanity", 90, 99, "mute")
        one = {"moments": self._sm()["moments"] + [word]}
        self.assertEqual(pass2.decisions_digest(self._sm()), pass2.decisions_digest(one))
        one["moments"][1] = dict(word, decision="cut")
        self.assertNotEqual(pass2.decisions_digest(self._sm()), pass2.decisions_digest(one))

    def test_a_box_nobody_paints_does_not_change_the_digest(self):
        """A mask is the whole screen for its span: a detector moving a rectangle, or a face
        found somewhere else, reaches no pixel and must not throw away finished segments."""
        self.assertEqual(pass2.decisions_digest(self._sm()),
                         pass2.decisions_digest(self._sm(
                             observations=[[12, 0.1, 0.1, 0.2, 0.2]], faces=[[12, 0.4, 0.1, 0.1, 0.1]],
                             coarse_boxes=[(0.3, 0.3, 0.1, 0.1)])))

    def test_moving_the_span_changes_the_digest(self):
        self.assertNotEqual(pass2.decisions_digest(self._sm()),
                            pass2.decisions_digest(self._sm(end_frame=44)))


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

    PLAN = [("copy", 0, 96), ("encode", 96, 168), ("copy", 168, 336)]
    FROM = {"film": "abc", "rate": "24000/1001", "size": [16, 9], "metadata": [None, 0, None]}

    def name(self, kind="encode", a=96, b=168, commands=(("ffmpeg", "-i", "/x/in.mkv", "-t", 3),), cover=(), **more):
        return pass2.piece_name(kind, a, b, pass2.piece_from("/x/in.mkv", commands, cover, **dict(self.FROM, **more)))

    def folder(self, *names):
        d = os.path.join(self.tmp, "segments")
        os.makedirs(d, exist_ok=True)
        for n in names:
            with open(os.path.join(d, n), "w") as f:
                f.write("x")
        return d

    def test_a_piece_is_known_by_everything_it_is_made_from(self):
        black, other = [(4, 9, lambda: b"black")], [(4, 9, lambda: b"black, and a word")]
        self.assertEqual(self.name(cover=black), self.name(cover=[(4, 9, b"black")]))
        names = [self.name(cover=black), self.name(cover=other), self.name(cover=[(4, 10, b"black")]), self.name(),
                 self.name(commands=[("ffmpeg", "-i", "/x/in.mkv", "-t", 4)]), self.name(film="abd"),
                 self.name(metadata=[2, 0, None]), self.name(b=169), self.name(kind="copy")]
        with mock.patch.object(pass2, "PICTURE_REV", pass2.PICTURE_REV + 1):
            names.append(self.name())
        self.assertEqual(len(set(names)), len(names))

    def test_and_not_by_where_the_film_lies(self):
        moved = pass2.piece_from("/y/in.mkv", [("ffmpeg", "-i", "/y/in.mkv", "-t", 3)], **self.FROM)
        self.assertEqual(pass2.piece_name("encode", 96, 168, moved), self.name())

    def test_only_pieces_of_a_stretch_that_is_still_wanted_stay(self):
        mine, copy = self.name(), self.name("copy", 0, 96)
        d = self.folder(mine, copy, mine + ".rpu", self.name("copy", 96, 168), self.name(b=200), "seg0000.hevc",
                        "manifest.json")
        self.assertEqual(pass2.keep_pieces(d, self.PLAN), 2)
        self.assertEqual(sorted(os.listdir(d)), sorted([mine, copy, mine + ".rpu"]))

    def test_and_of_one_stretch_only_the_piece_it_is_to_be(self):
        old, new, copy = self.name(), self.name(cover=[(4, 9, b"black")]), self.name("copy", 0, 96)
        d = self.folder(old, old + ".rpu", new, copy)
        pass2.drop_other_pieces(d, ("encode", 96, 168), new)
        self.assertEqual(sorted(os.listdir(d)), sorted([new, copy]))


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

    def test_a_probe_that_ran_and_failed_is_not_an_absence_either(self):
        """ffprobe answers "{}" and exit 1 of a file it cannot open: read as "carries none" (2026-12-29)."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "junk.mkv")
            with open(path, "wb") as f:
                f.write(b"no film at all" * 9000)
            md, cll, why = render.source_mastering(path)
        self.assertEqual((md, cll), (None, None))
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
        cmd = render.build_seg_decode_command("ffmpeg", "in.mkv", None, 100)
        self.assertNotIn("-ss", cmd)

    def test_ffmpegs_libx265_wrapper_is_never_used(self):
        # The 23-frame RPU misalignment can only happen through ffmpeg's own encoder. Decode only.
        cmd = render.build_seg_decode_command("ffmpeg", "in.mkv", 1.5, 100)
        self.assertNotIn("libx265", cmd)
        self.assertNotIn("-dolbyvision", cmd)
        self.assertIn("yuv4mpegpipe", cmd)

    def test_the_decode_carries_no_filter_and_cannot_be_given_one(self):
        """The black screen was painted here by drawbox, which takes 8-bit video only: ffmpeg
        converted around it in silence and every frame of the stretch lost two bits, covered or
        not (measured 2026-12-27). Covered frames are swapped in after the decode."""
        import inspect
        cmd = render.build_seg_decode_command("ffmpeg", "in.mkv", 1.5, 100)
        for flag in ("-vf", "-filter:v", "-filter_complex"):
            self.assertNotIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("-pix_fmt") + 1], "yuv420p10le")
        self.assertEqual(list(inspect.signature(render.build_seg_decode_command).parameters),
                         ["ffmpeg", "src", "seek_seconds", "frames"])
        src = inspect.getsource(pass2._encode_segment)
        self.assertIn("framepipe.switch", src)
        for gone in ("drawbox", "drawtext", "sendcmd", "mask_filter"):
            self.assertNotIn(gone, src)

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

    def test_the_map_names_its_edition_from_todays_name_the_tier_and_the_custom_filters(self):
        sm = {"source_name": "Drive (2011) {edition-Theatrical} [2160p HEVC].mkv", "tier": "PG",
              "nas_name": "Drive (2011) {edition-Theatrical} [2160p HDR10 DV HEVC].mkv",
              "plan_custom": {"also": ["hell"], "keeps": []}}
        self.assertEqual(pass2.edition_file_name(sm),
                         "Drive (2011) {edition-Filtered PG, also hell (Theatrical)} "
                         "[2160p HDR10 DV HEVC].mkv")

    def test_a_map_from_before_any_of_that_is_named_as_it_always_was(self):
        self.assertEqual(pass2.edition_file_name({"source_name": "Arrival (2016) [2160p].mkv"}),
                         "Arrival (2016) [2160p] {edition-Filtered PG}.mkv")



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

    def test_a_film_that_is_never_copied_is_encoded_in_pieces_too(self):
        """A stopped render goes on at the piece it was in. Until 2026-12-29 every film that
        cannot be copied (H.264, 8-bit, open keyframes: some 400 of 1,021) was ONE piece, so a
        Deactivate, a restart or a crash threw away hours."""
        for kw in ({"allow_copy": False}, {"kf": []}, {"kf": [12, 36, 60]}):
            plan = self._plan([(100, 200)], seg=10, **kw)
            self.assertEqual([k for k, _a, _b in plan], ["encode"] * len(plan))
            self.assertGreater(len(plan), 3)
            self.assertEqual((plan[0][1], plan[-1][2]), (0, 1460))
            for (_k, _a, b), (_k2, c, _d) in zip(plan, plan[1:]):
                self.assertEqual(b, c)
                self.assertIn(b, self.CUTS)

    def test_pieces_inside_a_black_stretch_are_joined_at_shot_cuts(self):
        """The cuts are places in the film and the splitter counts from the piece's start: it was
        handed the film's own numbers, so no join but the first region's was at a cut."""
        plan = self._plan([(700, 1300)], seg=5)
        inner = [b for k, _a, b in plan if k == "encode"][:-1]
        self.assertGreater(len(inner), 2)
        for b in inner:
            self.assertIn(b, self.CUTS)

    def test_a_stop_costs_minutes_not_the_better_part_of_an_hour(self):
        """MEASURED on the Ally, Pulp Fiction in 4K: 3 s a piece and 25 frames a second of nearly
        black picture. A real picture is slower."""
        self.assertLessEqual(pass2.shots_mod.SEG_SECONDS, 60)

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

    def test_how_a_covered_frame_is_made_is_part_of_the_resume_identity(self):
        """Segments encoded through the 8-bit box filter must never be spliced into a render made
        by the frame swap, and a reworded caption must not keep its old words on finished
        segments."""
        sm = {"fingerprint": "x", "tier": "PG", "moments": []}
        plan = [("encode", 0, 1460)]
        a = pass2.manifest_identity(sm, 1460, 1460, plan, {"captions": "aaaa"})
        self.assertEqual(a["picture"]["rev"], pass2.PICTURE_REV)
        self.assertNotEqual(a, pass2.manifest_identity(sm, 1460, 1460, plan, {"captions": "bbbb"}))
        self.assertGreaterEqual(pass2.PICTURE_REV, 2)

    def test_an_edition_made_by_an_older_renderer_is_not_this_maps_edition(self):
        from unittest import mock
        sm = {"tier": "PG", "moments": [{"id": "m1", "category": "nudity", "label": "Sex",
                                         "start_frame": 1, "end_frame": 9,
                                         "decision": "blackout"}]}
        now = pass2.render_digest(sm)
        with mock.patch.object(pass2, "PICTURE_REV", pass2.PICTURE_REV + 1):
            self.assertNotEqual(pass2.render_digest(sm), now)


class SummarySwitchTests(unittest.TestCase):
    """AI SUMMARIES ARE OPTIONAL (user-dictated 2026-12-27: "make the ai summaries optional
    behind a swatch in settings"). Off: the model is not asked, and the edition is not the one
    the same map makes with them on."""

    SM = {"tier": "PG", "shots": [0, 240], "moments": [
        {"id": "m1", "category": "nudity", "label": "Sex", "start_frame": 1, "end_frame": 240,
         "decision": "blackout"}]}

    def test_switched_off_the_model_is_never_asked(self):
        from unittest import mock
        with mock.patch.object(pass2.describe, "ensure") as ensure, \
                mock.patch.object(pass2.lexicon, "load") as load:
            got = pass2.summaries_for(self.SM, [], "24000/1001", "/p.mp4", "/out", summaries=False)
        self.assertEqual(got, ([], {"off": True}))
        ensure.assert_not_called()
        load.assert_not_called()

    def test_who_is_in_a_scene_is_asked_before_any_picture_of_it(self):
        """Somebody young in a scene of a body: the model never gets its frames. And where that cannot be asked, none is looked at."""
        from unittest import mock
        sm = dict(self.SM, vidangel={"timeline": [{"tag_id": 7, "category": "nudity", "description": "A teenage girl laughs. A man kisses her.",
                                                   "va_start": 0.0, "va_end": 9.0, "local_start": 0.0, "local_end": 9.0}]})
        sm["moments"] = [dict(self.SM["moments"][0], vidangel={"tags": [7]})]
        tracks = [{"id": "m1", "start_frame": 1, "end_frame": 240}]
        with mock.patch.object(pass2.describe, "ensure", return_value=([], {})) as ensure, \
                mock.patch.object(pass2.linetime, "left_out", return_value=(set(), "")), \
                mock.patch.object(pass2.lexicon, "load", return_value=(mock.Mock(**{"match.return_value": None}), "")), \
                mock.patch.object(pass2.progress, "note"):
            _notes, info = pass2.summaries_for(sm, tracks, "24000/1001", "/p.mp4", "/out")
            self.assertEqual(ensure.call_args[1]["young"], [(1, 240)])
            self.assertEqual([e["text"] for e in ensure.call_args[1]["told"] if e["text"]], [])
            self.assertEqual(sum(info["dropped"].values()), 1)
            ensure.reset_mock()
            with mock.patch.object(pass2.told, "quiet", side_effect=ValueError("no")):
                self.assertEqual(pass2.summaries_for(sm, tracks, "24000/1001", "/p.mp4", "/out")[0], [])
            ensure.assert_not_called()

    def test_switched_on_the_films_black_screens_are_described_at_its_tier(self):
        from unittest import mock
        lx = mock.Mock()
        lx.match.side_effect = lambda w: ("profanity", "mild", "hell") if w == "hell" else None
        with mock.patch.object(pass2.describe, "ensure",
                               return_value=(["note"], {"spans": 1})) as ensure, \
                mock.patch.object(pass2.lexicon, "load", return_value=(lx, "")), \
                mock.patch.object(pass2.progress, "note"):
            got = pass2.summaries_for(self.SM, ["t"], "24000/1001", "/p.mp4", "/out")
        self.assertEqual(got, (["note"], {"spans": 1}))
        args, kw = ensure.call_args
        self.assertEqual(args[0], ["t"])
        self.assertEqual(args[4], "/p.mp4")
        self.assertEqual(args[5], os.path.join("/out", "describe"))
        self.assertEqual(kw["tier"], "PG")
        self.assertIs(kw["banned"]("hell"), True)
        self.assertIs(kw["banned"]("door"), False)

    def test_both_halves_of_that_step_say_how_far_they_are(self):
        # Live-caught 2026-12-28 on Pulp Fiction: only the model's half had a readout, and the
        # frames are read first, for a quarter of an hour.
        from unittest import mock
        with mock.patch.object(pass2.describe, "ensure", return_value=([], {})) as ensure, \
                mock.patch.object(pass2.lexicon, "load", return_value=(mock.Mock(), "")), \
                mock.patch.object(pass2.progress, "note") as note:
            pass2.summaries_for(self.SM, ["t"], "24000/1001", "/p.mp4", "/out")
            kw = ensure.call_args[1]
            kw["on_frames"](12, 1900)
            kw["on_progress"](3, 480)
        said = [c[0][0] for c in note.call_args_list]
        self.assertIn("reading the frames behind the black screens (12 of 1900)", said)
        self.assertIn("describing what is behind the black screens (3 of 480)", said)

    def test_the_checks_on_the_finished_file_say_how_far_they_are(self):
        # Live-caught 2026-12-28 on Pulp Fiction: the checking step read "0/None" while it
        # read 46 black screens, the frame either side of each, and listened to 421 mutes.
        import inspect
        from unittest import mock
        with mock.patch.object(pass2.progress, "note") as note:
            pass2.checking("checking the black screens")(3, 230)
            pass2.listening("words", 406)
            pass2.listening("full", 15)
            pass2.listening("words", 1)
        self.assertEqual([c[0][0] for c in note.call_args_list],
                         ["checking the black screens (3 of 230)",
                          "listening to 406 muted words",
                          "listening to 15 muted scenes",
                          "listening to 1 muted word"])
        src = _whole_run()
        gates = src[src.index('progress.step("qc")'):src.index("mark_verified(out_path")]
        self.assertIn('on_progress=checking("checking the black screens")', gates)
        self.assertIn('beside = checking("checking the frame either side of each black '
                      'screen")', gates)
        self.assertIn("abort=abort, on_progress=beside)", gates)
        self.assertIn("on_stage=listening", gates)

    def test_a_passed_check_leaves_its_verdict_on_the_step(self):
        """Live-caught 2026-12-28 on Pulp Fiction's finished page: "Quality check 6m 39s" and
        nothing else, where an edition REUSED from an earlier run shows the whole verdict. The
        step was only ever closed by the upload beginning, which keeps no line."""
        import inspect
        src = _whole_run()
        after = src[src.index("mark_verified(out_path"):]
        self.assertIn('progress.done("qc", why)', after[:600])

    def test_the_row_moves_on_when_the_last_segment_is_done(self):
        """Live-caught 2026-12-28 on Drive: the count was reported as each segment BEGAN, so
        the row read "38 of 39 segments, about 20s left" through a join of the pieces, the sound and the
        mux, three and a half minutes on Drive and longer on a longer film. "Every long step
        says how far it is" (CLAUDE.md): the count is completed and each stage after it is
        named."""
        import inspect
        src = _whole_run()
        tail = src[src.index('report["stages"]["encode"]'):src.index('progress.step("qc")')]
        self.assertIn('progress.progress("render", len(plan), len(plan), "segments")', tail)
        sound = tail.index("# --- audio")
        mux = tail.index("# --- mux and gate")
        notes = [i for i in range(len(tail)) if tail.startswith("progress.note(", i)]
        self.assertTrue(any(sound < i < mux for i in notes), "nothing said while the sound is made")
        self.assertTrue(any(mux < i for i in notes), "nothing said while the file is put together")
        for word in (pass2.SOUNDING, pass2.MUXING):
            self.assertTrue(word and word[0].islower() and not word.endswith("."))

    def test_the_upload_step_says_what_went_up(self):
        """The finished page's Upload row read "5m 57s" and nothing else (2026-12-28): the
        edition's name is what to look for in Plex, and it was nowhere on the page."""
        import inspect
        name = "A Film (2001) {edition-Filtered PG} [2160p DV].mkv"
        self.assertEqual(pass2.shipped_line("/Media/Movies/A Film (2001)/" + name, 34368865782),
                         name + ", 34.4 GB, checked on the NAS")
        self.assertEqual(pass2.shipped_line("/Media/Movies/A Film (2001)/" + name, None),
                         name + ", checked on the NAS")
        self.assertEqual(pass2.shipped_line(None, None), "checked on the NAS")
        src = inspect.getsource(pass2._ship)
        self.assertIn('progress.done("upload", shipped_line(remote, _size(out_path)))', src)

    def test_the_render_hands_its_switch_to_that_step_and_to_the_editions_identity(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("summaries_for(sm, track_list, rate, proxy, out_dir, summaries, abort,", src)
        self.assertIn("described = describing(summaries, sm=sm)", src)
        # Asked of the gated edition, of one put together and not yet proven, for the mux's seed
        # and for the note the edition carries from there on.
        self.assertEqual(src.count("render_digest(sm, described, filled_by, voiced_by, worded_by)"), 4)
        self.assertIs(inspect.signature(pass2.run).parameters["summaries"].default, True)

    def test_the_render_hands_the_fill_switch_to_the_sound_and_to_the_editions_identity(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("filled_by = filling(sound_fill)", src)
        self.assertIn("fill=filled_by", src)
        self.assertIn("fills=fills", src)                       # and the gate is told of them
        self.assertIs(inspect.signature(pass2.run).parameters["sound_fill"].default, True)

    def test_switched_off_nothing_fills_the_edition_whatever_is_installed(self):
        from unittest import mock
        with mock.patch.object(pass2.soundfill, "model_ready", return_value=(True, "")):
            self.assertIsNone(pass2.filling(False))
            self.assertEqual(pass2.filling(True), pass2.soundfill.identity())
        # Without the model a mute has room tone (soundfill.make), and the edition is another one
        # than the model's: it is made again once the model is here.
        with mock.patch.object(pass2.soundfill, "model_ready", return_value=(False, "absent")):
            self.assertIn("room tone", pass2.filling(True))
            self.assertNotEqual(pass2.filling(True), pass2.soundfill.identity())

    def test_an_edition_made_with_fills_is_not_the_one_made_without(self):
        """And an edition made before there were fills, or with them off, keeps the very
        digest it had: nothing made the old way is made again for the fill's sake alone
        unless the fill is on and can be made."""
        old = pass2.render_digest(self.SM, "model/w3/f3")
        self.assertEqual(pass2.render_digest(self.SM, "model/w3/f3", None), old)
        self.assertNotEqual(pass2.render_digest(self.SM, "model/w3/f3", "HTDemucs@abc/r1"), old)
        self.assertNotEqual(pass2.render_digest(self.SM, "model/w3/f3", "HTDemucs@abc/r1"),
                            pass2.render_digest(self.SM, "model/w3/f3", "HTDemucs@abc/r2"))

    def test_its_subtitles_are_part_of_what_an_edition_is_and_none_is_as_before(self):
        import inspect
        old = pass2.render_digest(self.SM, "model/w3/f3", None, "v1")
        self.assertEqual(pass2.render_digest(self.SM, "model/w3/f3", None, "v1", None), old)
        self.assertNotEqual(pass2.render_digest(self.SM, "model/w3/f3", None, "v1", "abc"), old)
        self.assertIn("texts=worded,", inspect.getsource(pass2.run))

    def test_subtitles_that_cannot_be_read_never_stop_a_render(self):
        rec, info = pass2.texts_for({"moments": [], "tier": "PG", "fingerprint": "f", "extraction": {}}, "/no/such/film.mkv",
                                    {"streams": [{"index": 3, "codec_type": "subtitle", "codec_name": "subrip",
                                                  "tags": {"language": "eng"}}]}, {}, "24/1", 240, None, None, tempfile.mkdtemp())
        self.assertIsNone(rec)
        self.assertTrue(info["why"])

    def test_switched_off_nothing_describes_the_edition_whatever_is_installed(self):
        from unittest import mock
        with mock.patch.object(pass2.describe, "model_ready", return_value=(True, "")):
            self.assertIsNone(pass2.describing(False))
            self.assertEqual(pass2.describing(True), pass2.describe.identity())
        with mock.patch.object(pass2.describe, "model_ready", return_value=(False, "absent")):
            self.assertIsNone(pass2.describing(True))

    def told_map(self, sentence):
        return {"tier": "PG", "media": {"rate": "24/1"}, "shots": [0, 2400], "moments": [
            {"id": "m1", "category": "violence", "label": "Graphic Violence", "start_frame": 0,
             "end_frame": 480, "decision": "blackout", "vidangel": {"tags": [7]}}],
            "vidangel": {"timeline": [{"tag_id": 7, "local_start": 0.0, "local_end": 20.0,
                                       "description": sentence}]}}

    def test_what_vidangel_wrote_of_the_scenes_is_part_of_the_edition(self):
        """A film scanned again for its sentences is made again; one without any is the one it
        was; and with the switch off they change nothing, because nothing of them is shown."""
        from unittest import mock
        with mock.patch.object(pass2.describe, "model_ready", return_value=(True, "")):
            by = pass2.describe.identity()
            self.assertEqual(pass2.describing(True, sm=self.told_map("")), by)
            one = pass2.describing(True, sm=self.told_map("A man drowns another man."))
            self.assertTrue(one.startswith(by + "+told/"), one)
            self.assertNotEqual(one, pass2.describing(True, sm=self.told_map("Two men swim.")))
            self.assertIsNone(pass2.describing(False, sm=self.told_map("A man drowns another man.")))
        with mock.patch.object(pass2.describe, "model_ready", return_value=(False, "absent")):
            self.assertIsNone(pass2.describing(True, sm=self.told_map("")))
            self.assertIn("told/", pass2.describing(True, sm=self.told_map("A man drowns another man.")))

    def test_what_vidangel_wrote_comes_first_on_the_black_screen(self):
        from unittest import mock
        tracks = [{"id": "m1", "start_frame": 0, "end_frame": 480}]
        with mock.patch.object(pass2.describe, "ensure", return_value=([], {})) as ensure, \
                mock.patch.object(pass2.lexicon, "load", return_value=(mock.Mock(match=lambda w: None), "")), \
                mock.patch.object(pass2.progress, "note"):
            pass2.summaries_for(self.told_map("A man drowns another man."), tracks, "24/1", "/p.mp4", "/out")
        self.assertEqual([e["text"] for e in ensure.call_args[1]["told"]], ["A man drowns another man."])

    def test_a_line_that_takes_too_long_to_word_is_left_out_and_named(self):
        """2026-12-29: one sentence stood a film still for good, with no error."""
        from unittest import mock
        sm = self.told_map("A man drowns another man.")
        tracks = [{"id": "m1", "start_frame": 0, "end_frame": 480}]
        for left, told_lines, dropped in ((set(["A man drowns another man."]), [], {pass2.describe.TOO_SLOW: 1}),
                                          (set(), ["A man drowns another man."], {})):
            with mock.patch.object(pass2.describe, "ensure", side_effect=lambda *a, **k: ([], {"dropped": {}})) as ensure, \
                    mock.patch.object(pass2.linetime, "left_out", return_value=(left, "")) as asked, \
                    mock.patch.object(pass2.lexicon, "load", return_value=(mock.Mock(match=lambda w: None), "")), \
                    mock.patch.object(pass2.progress, "note"):
                _out, info = pass2.summaries_for(sm, tracks, "24/1", "/p.mp4", "/out")
                self.assertEqual(ensure.call_args[1]["too_slow"]([]), left)
            self.assertEqual([j["text"] for j in asked.call_args_list[0][0][0]], ["A man drowns another man."])
            self.assertEqual([e["text"] for e in ensure.call_args[1]["told"]], told_lines)
            self.assertEqual(info["dropped"], dropped)

    def test_an_edition_made_with_summaries_is_not_the_one_made_without(self):
        """Flip the switch after a render and the file on disk must not be reused as if it
        were what the switch now asks for."""
        without = pass2.render_digest(self.SM, None)
        self.assertEqual(pass2.render_digest(self.SM), without)
        self.assertNotEqual(pass2.render_digest(self.SM, "model/w3/f3"), without)
        self.assertNotEqual(pass2.render_digest(self.SM, "model/w3/f3"),
                            pass2.render_digest(self.SM, "model/w4/f3"))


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

    def test_the_copy_seek_allows_for_the_step_back_ffmpeg_takes(self):
        """Live-caught 2026-12-27 (user: "it shows blood for a split second before cutting
        away"; "the audio isn't aligned anymore"). ffmpeg takes 3/23 s off an input seek on a
        film with B-frames, so the midpoint after keyframe k landed BEFORE it and every copied
        stretch of Drive began 24 frames early. Asked for 3/23 s more, it lands on k."""
        import timing
        from fractions import Fraction
        rate = "24000/1001"
        for kf in (480, 61807, 14508):
            exact = Fraction(kf * 1001, 24000)
            landed = Fraction(timing.copy_seek_seconds(kf, rate)).limit_denominator(10 ** 9) \
                - Fraction(3, 23)
            self.assertGreaterEqual(landed, exact)
            self.assertLess(landed, exact + Fraction(1001, 24000))
            plain = timing.copy_seek_seconds(kf, rate, backoff=False)
            self.assertAlmostEqual(plain, float(exact) + 0.5 * 1001 / 24000.0, places=6)
            self.assertAlmostEqual(timing.copy_seek_seconds(kf, rate) - plain, 3 / 23.0, places=6)


class CopyProofTests(unittest.TestCase):
    """A copied stretch PROVES it begins with the frame it was cut at (live-caught 2026-12-27:
    the count was right, the first picture was 24 frames early, and the last frames of every
    blacked-out scene played after its black screen)."""

    RATE = "24000/1001"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = os.path.join(self.tmp, "seg.hevc")
        self.copies = []
        whole = mock.patch.object(pass2.probe, "strays", return_value=False)     # there is no film to look at
        whole.start()
        self.addCleanup(whole.stop)

    def run_with(self, lands, source_md5="a" * 32, count=None, a=480, b=1460, structure=None):
        """copy_segment with ffmpeg stood in for: `lands` maps a copy's -ss (None: no seek) to
        the checksum of the picture that copy begins with."""
        patch = mock.patch.object(pass2.render, "copied_structure", return_value=structure)
        patch.start()
        self.addCleanup(patch.stop)
        def fake(cmd, abort=None):
            res = mock.Mock(returncode=0, stdout="", stderr="", aborted=False)
            if "framemd5" in cmd:
                src = cmd[cmd.index("-i") + 1]
                if src == "film.mkv":
                    md5 = source_md5
                else:
                    with open(src) as f:
                        md5 = lands.get(f.read())
                res.stdout = "#format: frame checksums\n0, 0, 0, 1, 86400, %s\n" % md5 if md5 else ""
                return res
            seek = cmd[cmd.index("-ss") + 1] if "-ss" in cmd else None
            self.copies.append(seek)
            with open(cmd[-1], "w") as f:
                f.write(str(seek))
            return res
        n = (b - a) if count is None else count
        with mock.patch.object(pass2.procs, "run_capture", side_effect=fake), \
                mock.patch.object(pass2.render, "hevc_frame_count", return_value=n):
            return pass2.copy_segment("film.mkv", a, b, self.out, self.RATE)

    def seeks(self, a=480):
        import timing
        return ("%.6f" % timing.copy_seek_seconds(a, self.RATE),
                "%.6f" % timing.copy_seek_seconds(a, self.RATE, backoff=False))

    def test_a_copy_that_begins_with_the_right_picture_is_kept(self):
        first, _ = self.seeks()
        ok, why = self.run_with({first: "a" * 32})
        self.assertTrue(ok, why)
        self.assertEqual(self.copies, [first])
        self.assertTrue(os.path.exists(self.out))
        self.assertFalse(os.path.exists(self.out + ".part"))

    def test_a_copy_that_began_at_another_keyframe_is_made_again_the_other_way(self):
        first, plain = self.seeks()
        ok, why = self.run_with({first: "b" * 32, plain: "a" * 32})
        self.assertTrue(ok, why)
        self.assertEqual(self.copies, [first, plain])
        with open(self.out) as f:
            self.assertEqual(f.read(), plain)

    def test_a_copy_that_begins_with_the_wrong_picture_either_way_is_refused(self):
        first, plain = self.seeks()
        ok, why = self.run_with({first: "b" * 32, plain: "c" * 32})
        self.assertFalse(ok)
        self.assertIn("does not begin with that frame", why)
        self.assertIn("480", why)
        self.assertFalse(os.path.exists(self.out))
        self.assertFalse(os.path.exists(self.out + ".part"))

    def test_a_right_count_is_not_proof(self):
        """The copy is told how many packets to take, so the count was always right."""
        first, plain = self.seeks()
        ok, _ = self.run_with({first: "b" * 32, plain: "b" * 32}, count=980)
        self.assertFalse(ok)

    def test_a_copy_whose_picture_cannot_be_read_is_refused(self):
        ok, why = self.run_with({})
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(self.out))

    def test_a_source_frame_that_cannot_be_read_is_refused(self):
        first, _ = self.seeks()
        ok, why = self.run_with({first: "a" * 32}, source_md5=None)
        self.assertFalse(ok)
        self.assertIn("could not read frame 480", why)

    def test_a_wrong_count_is_still_refused(self):
        first, _ = self.seeks()
        ok, why = self.run_with({first: "a" * 32}, count=979)
        self.assertFalse(ok)
        self.assertIn("copied 979 frames, expected 980", why)

    def test_a_copy_that_failed_takes_its_half_file_away(self):
        """On a disk that filled up, half a stretch is the room the next try needs."""
        def full(cmd, abort=None):
            with open(cmd[-1], "w") as f:
                f.write("half")
            return mock.Mock(returncode=1, stdout="", stderr="No space left on device", aborted=False)
        with mock.patch.object(pass2.procs, "run_capture", side_effect=full):
            ok, why = pass2.copy_segment("film.mkv", 0, 480, self.out, self.RATE)
        self.assertFalse(ok)
        self.assertIn("No space left on device", why)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_frame_zero_needs_no_seek_and_no_proof(self):
        ok, why = self.run_with({}, a=0, b=480)
        self.assertTrue(ok, why)
        self.assertEqual(self.copies, [None])

    def converted(self, a=0, b=480, count=480, returncode=0, aborted=False, stderr=""):
        """copy_segment of a disc's film, with the conversion ending as told. (ok, why, what is left)."""
        def fake(cmd, abort=None):
            convert = "convert" in cmd
            with open(cmd[-1], "w") as f:
                f.write("one layer of " + open(cmd[cmd.index("-i") + 1]).read() if convert else "two")
            return mock.Mock(returncode=returncode if convert else 0, stdout="",
                             stderr=stderr, aborted=aborted and convert)
        counts = lambda path: count if path.endswith(".one.part") else b - a
        with mock.patch.object(pass2.procs, "run_capture", side_effect=fake), \
                mock.patch.object(pass2.render, "hevc_frame_count", side_effect=counts):
            ok, why = pass2.copy_segment("film.mkv", a, b, self.out, self.RATE, one_layer=True)
        return ok, why, sorted(os.listdir(self.tmp))

    def test_a_disc_s_stretch_is_kept_in_one_layer(self):
        ok, why, left = self.converted()
        self.assertTrue(ok, why)
        self.assertEqual(left, ["seg.hevc"])
        with open(self.out) as f:
            self.assertEqual(f.read(), "one layer of two")

    def test_a_conversion_that_did_not_finish_leaves_nothing_and_says_why(self):
        for kw, says in (({"returncode": 1, "stderr": "Invalid RPU"}, "Invalid RPU"),
                         ({"count": 479}, "479 frames"),
                         ({"aborted": True, "returncode": -15}, pass2.cancel.REASON)):
            ok, why, left = self.converted(**kw)
            self.assertFalse(ok, kw)
            self.assertIn(says, why)
            self.assertEqual(left, [], kw)

    def test_a_copy_cut_at_an_open_keyframe_is_refused(self):
        first, _ = self.seeks()
        ok, why = self.run_with({first: "a" * 32}, structure="the source has open keyframes")
        self.assertFalse(ok)
        self.assertIn("cannot be joined: the source has open keyframes", why)
        self.assertFalse(os.path.exists(self.out))
        self.assertFalse(os.path.exists(self.out + ".part"))

    @staticmethod
    def nal(kind, first=True, body=b"\x11" * 20):
        """One Annex B NAL of type `kind`; a picture's first slice when `first`."""
        return b"\x00\x00\x00\x01" + bytes([kind << 1, 1, 0x80 if first else 0x00]) + body

    def test_pictures_are_counted_by_their_first_slice_and_other_nals_are_not_pictures(self):
        n = self.nal
        stream = (n(32) + n(33) + n(34) + n(39) + n(62)          # VPS SPS PPS SEI, Dolby Vision RPU
                  + n(19) + n(19, first=False) + n(62)            # a keyframe in two slices
                  + n(1) + n(0) + n(1, first=False))
        self.assertEqual(render.picture_nal_types(stream), [19, 1, 0])
        self.assertEqual(render.picture_nal_types(b""), [])
        cut = (n(19) + n(1) + n(0))[:-22]                         # the last header is cut off
        self.assertEqual(render.picture_nal_types(cut), [19, 1])

    def test_a_frame_is_a_picture_not_a_piece_a_parser_split_off(self):
        """The last frame of Drive's disc stream is AUD, SEI, slice, END OF SEQUENCE, then its
        Dolby Vision RPU. ffprobe ends the access unit at the end-of-sequence NAL and counts the
        RPU after it as one more packet with no picture in it, so the film's last stretch read
        8,184 frames for the 8,183 it holds and the whole render failed on its final segment
        (live-caught 2026-12-27 on the Ally; decoding the stretch gives 8,183)."""
        n = self.nal
        frame = n(35) + n(39) + n(1) + n(62)
        last = n(35) + n(39) + n(0) + n(36, first=False, body=b"") + n(62)
        path = os.path.join(self.tmp, "tail.hevc")
        with open(path, "wb") as f:
            f.write(n(32) + n(33) + n(34) + n(35) + n(19) + n(62) + frame * 30 + last)
        self.assertEqual(render.hevc_frame_count(path), 32)
        # the same whatever size it is read in, a picture's header on a seam included
        for chunk in (7, 13, 27, 64, 4096):
            self.assertEqual(render.hevc_frame_count(path, chunk=chunk), 32, chunk)
        # a disc stream joined from two files carries an end-of-sequence in the MIDDLE too
        mid = os.path.join(self.tmp, "mid.hevc")
        with open(mid, "wb") as f:
            f.write(n(35) + n(19) + n(62) + frame * 3 + last + n(35) + n(19) + n(62) + frame * 2)
        self.assertEqual(render.hevc_frame_count(mid), 1 + 3 + 1 + 1 + 2)
        self.assertEqual(render.hevc_frame_count(os.path.join(self.tmp, "absent")), 0)
        self.assertEqual(render.hevc_frame_count(None), 0)
        empty = os.path.join(self.tmp, "empty.hevc")
        open(empty, "wb").close()
        self.assertEqual(render.hevc_frame_count(empty), 0)

    def test_a_stream_is_counted_a_piece_at_a_time(self):
        n = self.nal
        stream = n(32) + n(33) + n(34) + (n(35) + n(1) + n(1, first=False) + n(62)) * 9
        for size in (5, 7, 13, 64, 4096):
            pieces = [stream[i:i + size] for i in range(0, len(stream), size)]
            self.assertEqual(render.count_pictures(pieces), 9, size)
        self.assertEqual(render.count_pictures([]), 0)

    def test_the_command_that_hands_over_a_films_picture_stream(self):
        self.assertEqual(render.build_es_command("ffmpeg", "/in/film.mkv"),
                         ["ffmpeg", "-hide_banner", "-v", "error", "-i", "/in/film.mkv",
                          "-map", "0:v:0", "-c", "copy", "-bsf:v", "hevc_mp4toannexb",
                          "-f", "hevc", "-"])

    def test_a_film_without_dolby_vision_has_its_pictures_counted(self):
        """pass2's branch for a source with no Dolby Vision called a function that was never
        written (render.count_hevc_frames, since 2026-09-24; live-caught 2026-12-28 by
        test_names): the first HDR10 film would have died there, downloaded and scanned.
        With an RPU its length is the film's true frame count; without one the pictures are
        counted in the film's own stream, never the container's packets."""
        import threading
        ffmpeg = render.FFMPEG
        if not shutil.which(ffmpeg) and not os.path.exists(ffmpeg):
            self.skipTest("needs ffmpeg")
        film = os.path.join(self.tmp, "film.mkv")
        made = subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi",
                               "-i", "testsrc2=size=320x180:rate=24000/1001", "-frames:v", "53",
                               "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
                               "-x265-params", "keyint=12:bframes=3:log-level=error", "-y", film],
                              capture_output=True, text=True)
        if made.returncode != 0:
            self.skipTest("this ffmpeg cannot make the HEVC test film")
        self.assertEqual(render.source_frame_count(film), 53)
        # what cannot be counted is None, never a number: no file, a file that is no film,
        # a stream that is not HEVC, and a cancel
        self.assertIsNone(render.source_frame_count(os.path.join(self.tmp, "absent.mkv")))
        junk = os.path.join(self.tmp, "junk.mkv")
        with open(junk, "wb") as f:
            f.write(b"not a film" * 100)
        self.assertIsNone(render.source_frame_count(junk))
        stopped = threading.Event()
        stopped.set()
        self.assertIsNone(render.source_frame_count(film, abort=stopped))

    def test_the_render_counts_such_a_film_that_way(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("render.source_frame_count(source, abort=abort)", src)
        self.assertNotIn("count_hevc_frames", src)

    def test_a_closed_stretch_can_be_joined_and_an_open_one_cannot(self):
        self.assertIsNone(render.structure_verdict([19, 1, 0, 0, 1, 21, 1, 0]))
        self.assertIsNone(render.structure_verdict([21, 1, 1]))
        self.assertIn("open keyframes (3 picture(s)", render.structure_verdict([21, 9, 8, 8, 1, 0]))
        self.assertIsNone(render.structure_verdict([19, 1, 0, 21, 7, 6, 1]), "nothing is joined at its second")
        self.assertIn("open keyframes (2 picture(s)", render.structure_verdict([19, 7, 6, 1, 0, 21, 1]))
        self.assertIn("it ends at an open keyframe", render.structure_verdict([19, 1, 0, 21, 7, 6], whole=True))
        self.assertIsNone(render.structure_verdict([19, 1, 0, 21, 7, 6]), "the rest of it was not read")
        self.assertIsNone(render.structure_verdict([19, 1, 0, 21, 7, 6, 1], whole=True))
        self.assertIn("does not begin with a keyframe", render.structure_verdict([1, 0, 19]))
        self.assertIn("no picture could be read", render.structure_verdict([]))

    def test_a_file_is_read_in_pieces_without_losing_a_picture_at_a_seam(self):
        n = self.nal
        stream = n(32) + n(21) + b"".join(n(1) for _ in range(41)) + n(9) + n(1)
        path = os.path.join(self.tmp, "s.hevc")
        with open(path, "wb") as f:
            f.write(stream)
        whole = render.picture_nal_types(stream)
        self.assertEqual(len(whole), 44)
        for chunk in (7, 13, 27, 64, 4096):
            with mock.patch.object(render, "picture_nal_types", wraps=render.picture_nal_types) as spy:
                self.assertIn("open keyframes (1 picture(s)",
                              render.copied_structure(path, chunk=chunk), chunk)
                self.assertEqual(sum(len(c.args[0]) > 0 for c in spy.call_args_list) > 0, True)
        closed = os.path.join(self.tmp, "c.hevc")
        with open(closed, "wb") as f:
            f.write(n(32) + n(19) + b"".join(n(1) for _ in range(40)))
        for chunk in (7, 13, 27, 4096):
            self.assertIsNone(render.copied_structure(closed, chunk=chunk), chunk)
        cut = os.path.join(self.tmp, "e.hevc")
        with open(cut, "wb") as f:                   # it breaks off among the pictures shown before its last keyframe
            f.write(n(32) + n(19) + b"".join(n(1) for _ in range(40)) + n(21) + n(9) + n(9))
        for limit in (200, 1 << 20):
            self.assertIn("ends at an open keyframe", render.copied_structure(cut, limit=limit))
        with open(cut, "ab") as f:
            f.write(n(1))
        for limit in (200, 1 << 20):
            self.assertIsNone(render.copied_structure(cut, limit=limit))
        # only the first `limit` bytes are read
        self.assertIsNone(render.copied_structure(path, limit=200))
        self.assertIn("could not be read", render.copied_structure(os.path.join(self.tmp, "absent")))

    def test_the_picture_command_decodes_one_frame_and_hashes_it(self):
        cmd = render.build_picture_md5_command("ffmpeg", "seg.hevc")
        self.assertNotIn("-ss", cmd)
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "1")
        self.assertEqual(cmd[cmd.index("-f") + 1], "framemd5")
        self.assertEqual(cmd[cmd.index("-vf") + 1], render.PICTURE_PROBE)
        at = render.build_picture_md5_command("ffmpeg", "film.mkv", 20.0)
        self.assertLess(at.index("-ss"), at.index("-i"))
        self.assertEqual(at[at.index("-ss") + 1], "20.000000")

    def test_the_checksum_is_read_out_of_framemd5(self):
        text = "#software: Lavf\n#tb 0: 1001/24000\n0,          0,          0,        1,    86400, 0123456789abcdef0123456789abcdef\n"
        self.assertEqual(render.picture_md5(text), "0123456789abcdef0123456789abcdef")
        for nothing in ("", None, "#only a header\n", "0, 0, 0, 1, 86400, not-a-checksum\n"):
            self.assertIsNone(render.picture_md5(nothing))

    def test_the_copy_command_decodes_nothing(self):
        cmd = render.build_seg_copy_command("ffmpeg", "in.mkv", 20.04, 980, "out.hevc")
        self.assertEqual(cmd[cmd.index("-c") + 1], "copy")
        self.assertNotIn("-vf", cmd)
        self.assertNotIn("-pix_fmt", cmd)
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "980")



class CleanupOrderTests(unittest.TestCase):
    def test_intermediates_are_released_only_after_the_gate(self):
        """The segments are the resumable work until the output is verified, and as big as
        the film afterwards. Deleting them before the gate would mean a failed verify had
        nothing to resume from; keeping them after would fill the disk on film three of five."""
        import inspect
        src = _whole_run()
        gate = src.index("render.verify_output")
        wipe = src.index("drop_pieces(segdir)")
        self.assertLess(gate, wipe, "cleanup must come after the ship gate")
        # And the rejection path unlinks the output rather than keeping a bad file.
        self.assertIn("os.unlink(out_path)", src)



class DvAllowListTests(unittest.TestCase):
    """The ship gate used to verify what x265 was TOLD, not what the source was. A gate that
    verifies its own instruction verifies nothing."""

    def test_which_profile_8_is_accepted(self):
        import probe
        self.assertTrue(probe.maskable_verdict(8, 1, "smpte2084")[0])
        for compat in (0, 2, 4):
            ok, why = probe.maskable_verdict(8, compat, "smpte2084")
            self.assertFalse(ok, "profile 8 compat %d must be refused" % compat)
            self.assertIn("not 8.1", why)

    def test_a_disc_s_base_layer_only_where_the_file_says_it_is_pq(self):
        """8.6 is Profile 7's own HDR10 picture (Back to the Future, 2026-12-29)."""
        import probe
        ok, why = probe.maskable_verdict(8, 6, "smpte2084")
        self.assertTrue(ok)
        self.assertIn("converts to 8.1", why)
        for transfer in (None, "", "bt709", "arib-std-b67"):
            self.assertFalse(probe.maskable_verdict(8, 6, transfer)[0], transfer)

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

    def test_the_mux_is_told_the_rate_and_the_gate_times_the_picture(self):
        """Left at fps=None, mkvmerge stamped a spliced stream from its stretches' own headers
        and no gate measured the result (found 2026-12-27)."""
        import inspect
        src = _whole_run()
        self.assertNotIn("fps=None", src)
        self.assertIn("fps=rate", src[src.index("build_mux_command"):][:200])
        self.assertIn("rate=rate", src[src.index("render.verify_output"):][:250])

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
        rpu = src.index("render.extract_rpu(")
        self.assertLess(pre, rpu, "the audio precondition must precede the RPU extract")
        self.assertLess(pre, enc, "the audio precondition must precede any segment encode")

    def test_the_duration_gate_says_which_direction_the_mismatch_went(self):
        self.assertIn("runs past the end of", render.sound_length_verdict(110.0, 10.0)[1])
        self.assertIn("does not cover", render.sound_length_verdict(9.0, 10.0)[1])

    def test_the_output_audio_gate_runs_and_can_reject(self):
        import inspect
        src = _whole_run()
        self.assertIn("render.verify_audio", src)

    def test_every_output_gate_deletes_the_file_rather_than_leaving_a_bad_one(self):
        """There is no uncapped fallback here, so each gate must ship nothing. A gate added
        without the unlink would leave a rejected film on disk looking exactly like an accepted
        one: so there is ONE way to refuse (finish's `refuse`), and every gate takes it.
        test_carryon.py refuses at each of them for real."""
        import inspect
        src = inspect.getsource(pass2.finish)
        self.assertEqual(src.count('"output rejected: %s (shipped nothing)"'), 1)
        self.assertEqual(src.count("os.unlink(out_path)"), 1)
        for gate in ("render.verify_output", "render.verify_audio", "maskqc.check",
                     "edgeqc.check", "muteqc.check"):
            after = src[src.index(gate + "("):]
            self.assertLess(after.index("return refuse("), after.index("passes("), gate)
        # And nothing is told it passed anywhere else.
        self.assertNotIn("output rejected", inspect.getsource(pass2.run))

    def test_the_mask_gate_is_the_only_one_that_looks_at_pixels(self):
        """Frames, RPUs and audio seconds all pass perfectly on a file where the black rectangles
        landed in the wrong place, or where the filter chain was dropped and the render is just the
        source re-encoded — the counts do not change when the picture does."""
        import inspect
        src = _whole_run()
        self.assertIn("maskqc.check", src)
        self.assertLess(src.index("maskqc.check"), src.index("reclaim the intermediates"))

    def test_the_frames_beside_every_black_screen_are_held_against_the_source(self):
        """Live-caught 2026-12-28: the frame after a black screen was the hidden shot's last
        frame, and the mask gate passed it, because that frame is not black. The edge gate
        reads the frame either side of EVERY black range from the edition and from the source
        (edgeqc). After the mask gate (which proves where the black is), before anything is
        called verified or reclaimed, and it ships nothing on a refusal like the others."""
        import inspect
        src = _whole_run()
        self.assertIn("edgeqc.check(out_path, source, mask_spans(track_list), rate, total_frames",
                      src)
        self.assertLess(src.index("maskqc.check"), src.index("edgeqc.check"))
        self.assertLess(src.index("edgeqc.check"), src.index("mark_verified(out_path"))
        self.assertLess(src.index("edgeqc.check"), src.index("reclaim the intermediates"))
        gate = src[src.index("edgeqc.check"):src.index("THE MUTE GATE")]
        self.assertIn("return refuse(", gate)
        self.assertIn('report["edge_qc"]', gate)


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
        self.assertIn("seed=render_digest(sm, described, filled_by, voiced_by, worded_by)", __import__("inspect").getsource(pass2.run))



class SoundTrackTests(unittest.TestCase):
    """The edition's one track: its muted words filled when the fill is on and can be made
    (user, 2026-12-27: "you can use audio outside of that block to fill it in with ai"),
    and the plain mutes, exactly as before, whenever it is off or cannot. Never a gate."""

    SPANS, FULL = [(2.0, 3.0), (7.0, 7.5)], [(15.0, 17.0)]
    STREAM = {"channel_layout": "5.1(side)", "channels": 6, "sample_rate": "48000"}

    def setUp(self):
        from unittest import mock
        self.ran, self.asked = [], []
        self.result = mock.Mock(aborted=False, returncode=0, stderr="")
        self.answer = (None, "the track is 44100 Hz, and a fill is made at 48000")
        p1 = mock.patch.object(pass2.procs, "run_capture",
                               side_effect=lambda cmd, abort=None, **k: (self.ran.append(cmd), self.result)[1])
        p2 = mock.patch.object(pass2.soundfill, "track",
                               side_effect=lambda *a, **k: (self.asked.append((a, k)), self.answer)[1])
        p3 = mock.patch.object(pass2.progress, "note")
        for p in (p1, p2, p3):
            p.start()
            self.addCleanup(p.stop)

    def make(self, fill="HTDemucs@abc/r1", spans=None):
        return pass2.sound_track("/in/film.mkv", 1, self.STREAM, self.SPANS if spans is None else spans,
                                 self.FULL, "24000/1001", "/w", "/w/audio.eac3", fill=fill)

    def test_switched_off_the_plain_mutes_are_made_and_no_fill_is_tried(self):
        err, fills, info = self.make(fill=None)
        self.assertEqual((err, fills), (None, None))
        self.assertEqual(info, {"off": True, "mutes": {"voice": 0, "background": 0, "silent": 3,
                                                       "why": {"the fill is switched off": 3}}})
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.ran), 1)
        self.assertIn("eac3", self.ran[0])
        self.assertEqual(self.ran[0], pass2.render.build_audio_command(
            pass2.versions.FFMPEG, "/in/film.mkv", 1, self.SPANS, "/w/audio.eac3", "24000/1001",
            layout="5.1(side)", channel_mutes=None, source_channels=6, full_mutes=self.FULL))

    def test_a_film_with_no_muted_word_asks_for_no_fill(self):
        err, fills, info = self.make(spans=[])
        self.assertEqual((err, fills, self.asked, len(self.ran)), (None, None, [], 1))

    def test_a_filled_track_is_the_track_and_the_plain_one_is_not_made(self):
        rec = {"gaps": [{"lo": 0, "hi": 48000, "at": [0, 48000], "filled": True, "why": ""},
                        {"lo": 9, "hi": 99, "filled": False, "why": "under a muted scene"}],
               "identity": "HTDemucs@abc/r1", "device": "cuda"}
        self.answer = (rec, "")
        err, fills, info = self.make()
        self.assertIsNone(err)
        self.assertIs(fills, rec)
        self.assertEqual(self.ran, [])
        self.assertEqual(info, {"mutes": {"voice": 0, "background": 1, "silent": 0, "why": {}},
                                "filled": 1, "of": 2, "left": {"under a muted scene": 1},
                                "by": "HTDemucs@abc/r1", "device": "cuda"})
        a, k = self.asked[0]
        self.assertEqual(a[:7], ("/in/film.mkv", 1, self.STREAM, self.SPANS, self.FULL, "/w",
                                 "/w/audio.eac3"))
        self.assertTrue(callable(k["prove"]))                  # proven as it is encoded
        self.assertTrue(callable(k["on_progress"]))

    def test_a_fill_that_cannot_be_made_is_the_plain_mutes_and_a_reason(self):
        err, fills, info = self.make()
        self.assertEqual((err, fills), (None, None))
        why = "the track is 44100 Hz, and a fill is made at 48000"
        self.assertEqual(info, {"fallback": why, "mutes": {"voice": 0, "background": 0, "silent": 3,
                                                           "why": {why: 3}}})
        self.assertEqual(len(self.ran), 1)

    def test_a_cancel_during_the_fill_is_a_cancel(self):
        self.answer = (None, pass2.cancel.REASON)
        err, fills, _info = self.make()
        self.assertEqual(err, {"error": pass2.cancel.REASON, "cancelled": True})
        self.assertEqual(self.ran, [])

    def test_the_plain_command_failing_is_still_a_failed_render(self):
        self.result.returncode, self.result.stderr = 1, "boom"
        err, _fills, _info = self.make(fill=None)
        self.assertEqual(err, {"error": "audio encode failed: boom"})
        self.result.aborted = True
        err, _fills, _info = self.make(fill=None)
        self.assertEqual(err, {"error": pass2.cancel.REASON, "cancelled": True})

    def test_what_the_page_and_the_report_say(self):
        self.assertEqual(pass2.fill_line({"off": True}),
                         "muted words are plain silence, the fill is switched off in Settings")
        self.assertEqual(pass2.fill_line({"fallback": "no model"}),
                         "muted words are plain silence, the fill could not be made: no model")
        self.assertEqual(pass2.fill_line({"filled": 48, "of": 50, "by": "HTDemucs@abc/r1", "device": "cuda",
                                          "left": {"under a muted scene": 2}}),
                         "48 of 50 muted word(s) filled from the sound round them by "
                         "HTDemucs@abc/r1; 2 left silent (2 under a muted scene)")
        self.assertEqual(pass2.fill_line({"filled": 3, "of": 3, "by": "M", "left": {}}),
                         "3 of 3 muted word(s) filled from the sound round them by M")
        seen = []
        from unittest import mock
        with mock.patch.object(pass2.progress, "note", side_effect=seen.append):
            pass2.listening("fills", 48)
            pass2.listening("fills", 1)
        self.assertEqual(seen, ["listening to 48 filled words", "listening to 1 filled word"])


if __name__ == "__main__":
    unittest.main()


class FullMuteTests(unittest.TestCase):
    """A picture moment decided "black screen AND muted" silences every speaker for its span, and
    that decision — read from the film's subtitles (dialogue.py) — is the only thing that mutes a
    picture moment. A plain `blackout` keeps all of its sound (user-dictated 2026-12-27: "it
    should just be muted fully and blacked out, or just blacked out")."""

    def _sm(self, moments):
        return {"moments": moments, "media": {"rate": "24000/1001", "total_frames": 5000}}

    def test_only_the_muted_kind_earns_a_full_mute(self):
        sm = self._sm([_m("s1", "sexual", None, 1000, 1400, "blackout+mute"),
                       _m("s2", "sexual", None, 2000, 2400, "blackout"),
                       _m("s3", "nudity", "X", 3000, 3400, "pending"),
                       _m("L1", "language", "profanity", 300, 340, "mute")])
        full = pass2.full_mute_moments(sm)
        self.assertEqual([(m["start_frame"], m["end_frame"], m["paired_with"]) for m in full],
                         [(1000, 1400, "s1")])

    def test_a_sound_only_tag_takes_every_speaker_and_no_picture(self):
        """A VidAngel tag typed "audio" under a scene heading (vidalign.sound_seeds): the sound
        IS the content, and it is not a word in the dialogue speaker, so the whole mix goes for
        the stretch. Nothing is blacked out for it."""
        heard = dict(_m("a1", "language", "Sex", 1000, 1200, "mute"),
                     vidangel={"tags": [7], "sound_only": True})
        kept = dict(_m("a2", "language", "Sex", 2000, 2200, "doesnt_count"),
                    vidangel={"tags": [8], "sound_only": True})
        sm = self._sm([heard, kept, _m("L1", "language", "profanity", 300, 340, "mute")])
        self.assertEqual([(m["start_frame"], m["end_frame"], m["paired_with"])
                          for m in pass2.full_mute_moments(sm)], [(1000, 1200, "a1")])
        self.assertEqual(pass2.approved_visual(sm), [])

    def test_full_mutes_become_spans_through_the_SAME_span_builder_as_language(self):
        """Two ways to turn a decision into a silence is two places for them to disagree."""
        sm = self._sm([_m("s1", "sexual", None, 2400, 4800, "blackout+mute")])
        spans = pass2.mute_spans(pass2.full_mute_moments(sm), "24/1")
        self.assertEqual(spans, [(100.0, 200.0)])

    def test_the_renderer_hands_the_full_mutes_to_the_audio_encode(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("full_mute_moments", src)
        self.assertLess(src.index("full_mute_moments"), src.index("sound_track(source, aidx, astream, spans, full,"))
        self.assertNotIn("paired_mute_spans", src)
        # sound_track hands them to the encode, and to the fill, which keeps clear of them
        made = inspect.getsource(pass2.sound_track)
        self.assertIn("full_mutes=full", inspect.getsource(pass2.plain_sound))
        self.assertIn("soundfill.track(\n            source, aidx, astream, spans, full,", made)

    def test_a_full_mute_takes_every_speaker_after_the_word_mutes_took_one(self):
        import render
        cmd = render.build_audio_command("ffmpeg", "in.mkv", 1, [(10.0, 11.0)], "out.eac3",
                                         "24/1", layout="5.1(side)",
                                         channel_mutes={"FC": [(10.0, 11.0)]}, source_channels=6,
                                         full_mutes=[(100.0, 200.0)])
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("[spk]volume=enable='between(t,100.000,200.000)':volume=0[a]", fc)
        self.assertIn("[0:a:1]", fc)
        self.assertEqual(cmd[cmd.index("-map") + 1], "[a]")

    def test_with_no_speaker_to_isolate_both_kinds_mute_the_whole_track(self):
        import render
        cmd = render.build_audio_command("ffmpeg", "in.mkv", 0, [(10.0, 11.0)], "out.eac3", "24/1",
                                         full_mutes=[(100.0, 200.0), (5.0, 5.0)])
        af = cmd[cmd.index("-af") + 1]
        self.assertEqual(af.count("volume=0"), 2)
        self.assertIn("between(t,100.000,200.000)", af)

    def test_no_full_mutes_leaves_the_command_exactly_as_it_was(self):
        import render
        args = ("ffmpeg", "in.mkv", 1, [(10.0, 11.0)], "out.eac3", "24/1")
        kw = dict(layout="5.1(side)", channel_mutes={"FC": [(10.0, 11.0)]}, source_channels=6)
        self.assertEqual(render.build_audio_command(*args, **kw),
                         render.build_audio_command(*args, full_mutes=[], **kw))


class EverySpeakerMuteTests(unittest.TestCase):
    """A muted word takes every speaker (user-dictated 2026-12-27, of Drive's edition: "I can
    still hear the swear word, even though it was 'cut', it is quieter but I can still hear it.
    All audio tracks should mute when something bad is said"; "don't use any audio that happens
    at the same time as the swear word"). It replaces his rule of 2026-09-23 ("all mutes should
    be speaker based"): the word muted in the centre was still in the front left and right."""

    SPANS = [(10.0, 10.6), (95.25, 96.0)]

    def test_the_renderer_no_longer_picks_a_speaker_for_a_word(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertNotIn("dialogue_channels(", src)
        self.assertIn("targets = ()", src)
        # the track itself is made by sound_track (2026-12-28), filled or plain: no speaker
        # is named there either
        made = inspect.getsource(pass2.sound_track)
        self.assertNotIn("dialogue_channels(", made)
        self.assertIn("channel_mutes=None", inspect.getsource(pass2.plain_sound))

    def test_a_word_span_silences_the_whole_mix(self):
        """With no speaker named, the audio command gates the track itself: one volume gate
        on every channel, no channelsplit."""
        cmd = render.build_audio_command("ffmpeg", "film.mkv", 1, self.SPANS, "a.eac3",
                                         "24000/1001", layout="7.1", channel_mutes=None,
                                         source_channels=8)
        self.assertNotIn("-filter_complex", cmd)
        af = cmd[cmd.index("-af") + 1]
        self.assertNotIn("channelsplit", af)
        self.assertIn("volume=", af)
        for lo, hi in self.SPANS:
            self.assertIn("%g" % lo, af)
        self.assertEqual(cmd[cmd.index("-map") + 1], "0:a:1")

    def test_the_gate_listens_on_every_speaker_for_a_word(self):
        """muteqc is handed no speaker names, which is its word for the whole mix."""
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("listen_for = (list(spans), list(full), list(targets or ()))", src)

    def test_the_report_says_every_speaker(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("audio_channels", src)
        self.assertIn("every speaker is silent for a muted word", src)


class PipeBlameTests(unittest.TestCase):
    """The first thing to break is the reason. Found 2026-12-27: the decode died on a missing
    filter, x265 was handed nothing and said so, and the film reported x265's line."""

    X265_EMPTY = "x265 [error]: unable to open input file <->"

    def test_a_decode_that_failed_is_blamed_before_the_encoder_it_starved(self):
        why = pass2.pipe_blame(8, "No such filter: 'drawtext'", 1, self.X265_EMPTY,
                               pass2.framepipe.PipeError("the decoder produced no picture"))
        self.assertIn("decode failed", why)
        self.assertIn("drawtext", why)
        self.assertNotIn("x265", why)

    def test_an_encoder_that_died_is_blamed_not_the_decode_it_hung_up_on(self):
        why = pass2.pipe_blame(-13, "", 1, "x265 [info]: banner\nx265 [error]: bad --vbv-maxrate",
                               BrokenPipeError(32, "Broken pipe"))
        self.assertEqual(why, "x265 failed: x265 [error]: bad --vbv-maxrate")
        why = pass2.pipe_blame(1, "av_interleaved_write_frame(): Broken pipe", 1,
                               "x265 [error]: out of memory", BrokenPipeError(32, "Broken pipe"))
        self.assertIn("out of memory", why)

    def test_a_decoder_that_exits_cleanly_with_a_bad_stream_is_still_the_decode(self):
        why = pass2.pipe_blame(0, "", 0, "", pass2.framepipe.PipeError("frame 3 is cut short"))
        self.assertIn("decode failed: frame 3 is cut short", why)

    def test_nothing_wrong_is_none(self):
        self.assertIsNone(pass2.pipe_blame(0, "", 0, "encoded 100 frames", None))

    def test_x265s_error_line_is_found_under_its_progress(self):
        log = "x265 [info]: HEVC encoder version 4.1\r[10.0%] 5/50 frames\rx265 [error]: nope\n"
        self.assertEqual(pass2.x265_error(log), "x265 [error]: nope")
        self.assertEqual(pass2.x265_error("only\nthe last line"), "the last line")
        self.assertEqual(pass2.x265_error(""), "")


class SpokenWiringTests(unittest.TestCase):
    """The film's own captions on its black screens (engine/spoken.py; user-dictated
    2026-12-27: "captions should always appear inside blacked out scenes", and later that day
    "the subtitles shouldn't appear on blacked blocks that still have sound")."""

    RATE = "24/1"
    SM = {"tier": "PG", "moments": [
        {"id": "m1", "category": "nudity", "label": "Sex", "decision": "blackout+mute",
         "start_frame": 240, "end_frame": 480},
        {"id": "m2", "category": "violence", "label": "Graphic Violence", "decision": "blackout",
         "start_frame": 960, "end_frame": 1200}]}
    TRACKS = [{"id": "m1", "start_frame": 240, "end_frame": 480},
              {"id": "m2", "start_frame": 960, "end_frame": 1200}]

    def _scan(self, cues):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "subtitles.json"), "w") as f:
            json.dump({"cues": cues}, f)
        return d

    def test_the_lines_come_from_the_scans_folder_at_their_own_times(self):
        d = self._scan([{"track": "s1", "role": "full", "start_cs": 1200, "end_cs": 1400,
                         "text": "We should not be here."},
                        {"track": "s1", "role": "full", "start_cs": 3000, "end_cs": 3200,
                         "text": "Nobody sees this one."}])
        rows, info = pass2.spoken_for(self.SM, self.TRACKS, self.RATE, d)
        self.assertEqual([(r["start_frame"], r["end_frame"], r["text"]) for r in rows],
                         [(288, 336, "We should not be here.")])
        self.assertEqual((info["source"], info["shown"]), ("subtitles", 1))

    def test_a_black_screen_that_keeps_its_sound_carries_no_lines(self):
        """m2 is black with its sound on: its line is heard, so it is not printed."""
        d = self._scan([{"track": "s1", "role": "full", "start_cs": 1200, "end_cs": 1400,
                         "text": "Read, because the scene is silent."},
                        {"track": "s1", "role": "full", "start_cs": 4200, "end_cs": 4400,
                         "text": "Heard, because the sound is on."}])
        rows, info = pass2.spoken_for(self.SM, self.TRACKS, self.RATE, d)
        self.assertEqual([r["text"] for r in rows], ["Read, because the scene is silent."])
        self.assertEqual(info["shown"], 1)

    def test_a_film_whose_black_screens_all_keep_their_sound_says_so(self):
        sm = {"tier": "PG", "moments": [dict(self.SM["moments"][1])]}
        d = self._scan([{"track": "s1", "role": "full", "start_cs": 4200, "end_cs": 4400,
                         "text": "Heard, because the sound is on."}])
        rows, info = pass2.spoken_for(sm, [self.TRACKS[1]], self.RATE, d)
        self.assertEqual(rows, [])
        self.assertIn("sound", info["why"])

    def test_the_frames_whose_sound_is_off(self):
        self.assertEqual(pass2.silent_frames(self.SM), [(240, 480)])
        sound_only = {"id": "m3", "category": "language", "decision": "mute",
                      "start_frame": 1100, "end_frame": 1300, "vidangel": {"sound_only": True}}
        word = {"id": "m4", "category": "language", "decision": "mute",
                "start_frame": 1000, "end_frame": 1010, "text": "damn"}
        sm = {"tier": "PG", "moments": self.SM["moments"] + [sound_only, word]}
        self.assertEqual(pass2.silent_frames(sm), [(240, 480), (1100, 1300)],
                         "a muted WORD is a moment of quiet, not a scene with its sound off")
        self.assertEqual(pass2.silent_frames({}), [])

    def test_a_sound_only_mute_over_a_black_screen_is_read_there(self):
        """VidAngel takes the sound of part of a scene whose picture is black for another
        reason: on those frames nothing is heard, so the lines are shown."""
        sound_only = {"id": "m3", "category": "language", "decision": "mute",
                      "start_frame": 1080, "end_frame": 1300, "vidangel": {"sound_only": True}}
        sm = {"tier": "PG", "moments": self.SM["moments"] + [sound_only]}
        d = self._scan([{"track": "s1", "role": "full", "start_cs": 4100, "end_cs": 4300,
                         "text": "Still heard here."},
                        {"track": "s1", "role": "full", "start_cs": 4600, "end_cs": 4800,
                         "text": "Read here."}])
        rows, _info = pass2.spoken_for(sm, self.TRACKS, self.RATE, d)
        self.assertEqual([r["text"] for r in rows], ["Read here."])

    def test_segments_with_lines_on_sound_kept_black_screens_are_never_resumed(self):
        self.assertGreaterEqual(pass2.PICTURE_REV, 6)

    def test_the_lines_are_worded_for_the_films_own_level(self):
        """The hub, 2026-12-28: sexual lines were printed word for word at PG. The one rule is
        lineword.fit, and the render's lines come through it at the map's own tier."""
        d = self._scan([{"track": "s1", "role": "full", "start_cs": 1200, "end_cs": 1400,
                         "text": "Will you give me oral pleasure?"}])
        said = {}
        for tier in ("PG-13", "PG", "G"):
            rows, info = pass2.spoken_for(dict(self.SM, tier=tier), self.TRACKS, self.RATE, d)
            said[tier] = [r["text"] for r in rows]
            want, _ = pass2.lineword.fit(
                [{"id": "say0001", "start_frame": 288, "end_frame": 336,
                  "text": "Will you give me oral pleasure?"}],
                self.SM["moments"], self.RATE, tier)
            self.assertEqual(said[tier], [r["text"] for r in want], tier)
            self.assertIn("left_out", info)
        self.assertEqual([said[t] for t in ("PG-13", "PG", "G")],
                         [["Will you make love to me?"], ["Will you kiss me?"],
                          ["Will you kiss me?"]])

    def test_a_scene_whose_every_line_is_left_out_says_why(self):
        d = self._scan([{"track": "s1", "role": "full", "start_cs": 1200, "end_cs": 1400,
                         "text": "Oh, yes! Don't stop!"}])
        rows, info = pass2.spoken_for(self.SM, self.TRACKS, self.RATE, d)
        self.assertEqual(rows, [])
        self.assertEqual(info["left_out"], 1)
        self.assertIn("left out", info["why"])

    def test_segments_with_a_line_worded_for_no_level_are_never_reused(self):
        self.assertGreaterEqual(pass2.PICTURE_REV, 8)

    def test_a_film_with_nothing_to_read_is_a_reason_and_never_an_error(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for scan in (d, "", os.path.join(d, "missing")):
            rows, info = pass2.spoken_for(self.SM, self.TRACKS, self.RATE, scan)
            self.assertEqual(rows, [])
            self.assertTrue(info["why"])
        rows, info = pass2.spoken_for(self.SM, self.TRACKS, self.RATE,
                                      self._scan([{"track": "s1", "start_cs": 9000,
                                                   "end_cs": 9100, "text": "Far away."}]))
        self.assertEqual(rows, [])
        self.assertIn("nothing is said", info["why"])
        with mock.patch.object(pass2.spoken, "load", side_effect=RuntimeError("boom")):
            rows, info = pass2.spoken_for(self.SM, self.TRACKS, self.RATE, d)
        self.assertEqual(rows, [])
        self.assertIn("boom", info["why"])

    def test_the_frames_that_are_given_another_sound(self):
        """What the reason line is told (captions.lines_for's `remade`), before the picture is
        made: the scenes this edition gives a sound to. None with the fill off, and none on a
        machine that cannot listen to a scene, where every one of them stays silent."""
        sm = {"tier": "PG", "moments": [dict(self.SM["moments"][0]),
                                        dict(self.SM["moments"][1], decision="blackout+mute")]}
        for softener, want in (((False, "no"), [(240, 480)]), ((True, ""), [(240, 480), (960, 1200)])):
            with mock.patch.object(pass2.soundfill, "listener_ready", return_value=("/m", "")), \
                    mock.patch.object(pass2.soundfill, "softener_ready", return_value=softener):
                self.assertEqual(pass2.remade_frames(sm, self.RATE, "bs-roformer/1"), want)
                self.assertEqual(pass2.remade_frames(sm, self.RATE, None), [])
        with mock.patch.object(pass2.soundfill, "listener_ready", return_value=(None, "no")):
            self.assertEqual(pass2.remade_frames(sm, self.RATE, "bs-roformer/1"), [])

    def test_the_render_tells_the_reason_line_which_scenes_those_are(self):
        import inspect
        self.assertIn("remade=remade_frames(sm, rate, filled_by)", inspect.getsource(pass2.reasons_for))

    def test_only_lines_read_in_silence_cost_the_sentence_its_time(self):
        heard = [{"id": "say0001", "start_frame": 250, "end_frame": 300, "text": "Ten chars."},
                 {"id": "say0002", "start_frame": 1000, "end_frame": 1050, "text": "Heard, not read."}]
        busy = pass2.read_not_heard(self.SM, heard)
        self.assertEqual(busy(240, 480), 10)       # the muted scene
        self.assertEqual(busy(300, 480), 0)        # the line began before this span
        self.assertEqual(busy(960, 1200), 0)       # the sound is on: it is heard
        self.assertEqual(pass2.read_not_heard(self.SM, [])(240, 480), 0)

    def test_the_render_reads_them_draws_them_and_counts_them_in_the_picture(self):
        import inspect
        src = inspect.getsource(pass2.run)
        self.assertIn("spoken_for(sm, track_list, rate, os.path.dirname(proxy or \"\"))", src)
        self.assertIn("notes=note_ids, spoken=heard_ids)", src)
        self.assertIn("captions.shown(texts, drawn, note_ids, heard_ids)", src)
        self.assertIn("notes=said, spoken=heard)", src)
        self.assertIn('"spoken": spoken.digest(heard)', src)
        self.assertGreaterEqual(pass2.PICTURE_REV, 4)

    def test_segments_copied_a_keyframe_early_are_never_resumed(self):
        """Live-caught 2026-12-27: every copied stretch of Drive began a keyframe early with
        the right count. The revision moved with the fix, so a render resumed in a folder
        made before it starts its segments again instead of joining the old ones."""
        self.assertGreaterEqual(pass2.PICTURE_REV, 5)

    def test_a_stretch_encoded_before_the_decode_stopped_repeating_frames_is_not_reused(self):
        self.assertGreaterEqual(pass2.PICTURE_REV, 7)

    def test_a_swear_word_never_blacks_the_picture_in_the_render(self):
        """User-dictated 2026-12-28: "the picture should never black out when the only trigger
        is a swear word". A map made the day before still says "blackout+mute" under the word
        heading's own category; loaded today it blacks no frame and its stretch is silent."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        sm = segmap.new_map("47400494055-abc", "/x/Drive.mkv", 6034.5, "24000/1001", 3840, 2160)
        sm["media"]["total_frames"] = 144680
        sm["moments"] = [
            {"id": "m0015", "category": "onscreen", "label": "Profanity",
             "decision": "blackout+mute", "start_frame": 45248, "end_frame": 45585,
             "sources": ["vidangel"], "vidangel": {"tags": [2506288]}},
            {"id": "m0016", "category": "language", "label": "profanity", "decision": "mute",
             "start_frame": 45277, "end_frame": 45344, "sources": ["asr", "vidangel"]},
            {"id": "m0034", "category": "violence", "label": "Graphic Violence",
             "decision": "blackout", "start_frame": 77616, "end_frame": 77809,
             "sources": ["vidangel"]}]
        path = os.path.join(d, "map.json")
        with open(path, "w") as f:
            json.dump(sm, f)
        loaded, why = segmap.load(path)
        self.assertEqual(why, "loaded")
        self.assertEqual([(m["id"]) for m in pass2.approved_visual(loaded)], ["m0034"])
        self.assertEqual(pass2.mask_spans(pass2.build_tracks(loaded, 1)), [(77616, 77809)])
        self.assertIn((45248, 45585), pass2.silent_frames(loaded))
        self.assertEqual(spoken.where_silent(pass2.build_tracks(loaded, 1),
                                             pass2.silent_frames(loaded)), [])

    def test_only_a_scene_category_is_ever_blacked(self):
        """The render's own list, whatever reached the map and however: a moment that is not
        nudity, violence or a sex scene makes no black frame (the day-old category for a
        swear word here, straight from a map that skipped the loader)."""
        raw = {"moments": [
            {"id": "a", "category": "onscreen", "decision": "blackout+mute",
             "start_frame": 10, "end_frame": 40},
            {"id": "b", "category": "something new", "decision": "blackout",
             "start_frame": 50, "end_frame": 60},
            {"id": "c", "category": "language", "decision": "blackout",
             "start_frame": 70, "end_frame": 80},
            {"id": "d", "category": "sexual", "decision": "blackout+mute",
             "start_frame": 90, "end_frame": 99}]}
        self.assertEqual([m["id"] for m in pass2.approved_visual(raw)], ["d"])
        # "seen" since 2026-12-29: a word WRITTEN in the picture. One that is said never blacks it.
        self.assertEqual(pass2.PICTURE_CATEGORIES, ("nudity", "violence", "sexual", "seen"))


class BlackFrameTests(unittest.TestCase):
    TRACKS = [{"id": "a", "start_frame": 10, "end_frame": 20},
              {"id": "b", "start_frame": 15, "end_frame": 30}]

    def test_a_spoken_line_is_on_its_own_frames_and_cannot_black_one_out(self):
        drawn = {"One": (4, 2, b"\xff" * 8, 54), "Run.": (4, 2, b"\x80" * 8, 54)}
        said = [{"id": "say0001", "start_frame": 12, "end_frame": 18, "text": "Run."},
                {"id": "say0002", "start_frame": 32, "end_frame": 38, "text": "Run."}]
        b = pass2.BlackFrames((64, 48), (64, 48, 0, 0),
                              {"a": "One", "say0001": "Run.", "say0002": "Run."},
                              drawn, 573, spoken=said)
        cover = b.cover(0, 40, self.TRACKS)
        self.assertEqual([(lo, hi) for lo, hi, _f in cover],
                         [(10, 12), (12, 15), (15, 18), (18, 20), (20, 30)])
        self.assertNotEqual(cover[0][2](), cover[1][2]())
        self.assertEqual(cover[0][2](), cover[3][2]())
        self.assertEqual([t for t, _x, _y in b.placed(("a", "say0001"))], ["One", "Run."])
        ys = dict((t, y) for t, _x, y in b.placed(("a", "say0001")))
        self.assertGreater(ys["Run."], ys["One"])            # at the bottom, under the reason

    def test_a_stretch_with_thirty_lines_holds_no_picture_before_its_turn(self):
        drawn = dict(("t%d" % i, (4, 2, b"\xff" * 8, 54)) for i in range(30))
        said = [{"id": "s%d" % i, "start_frame": 10 * i, "end_frame": 10 * i + 10, "text": "t%d" % i} for i in range(30)]
        b = pass2.BlackFrames((64, 48), (64, 48, 0, 0), dict((s["id"], s["text"]) for s in said), drawn, 573, spoken=said)
        with mock.patch.object(pass2.framepipe, "compose", wraps=pass2.framepipe.compose) as compose:
            cover = b.cover(0, 300, [{"id": "a", "start_frame": 0, "end_frame": 300}])
            self.assertEqual((len(cover), compose.call_count), (30, 0))
            self.assertEqual(cover[7][2](), b.frame(("a", "s7")))

    def _black(self, drawn=None, texts=None):
        return pass2.BlackFrames((64, 48), (64, 48, 0, 0), texts or {}, drawn or {}, 573)

    def test_every_covered_run_gets_a_whole_frame_of_the_right_size(self):
        cover = self._black().cover(0, 40, self.TRACKS)
        self.assertEqual([(lo, hi) for lo, hi, _f in cover], [(10, 15), (15, 20), (20, 30)])
        for _lo, _hi, frame in cover:
            self.assertEqual(len(frame()), pass2.framepipe.frame_size(64, 48))

    def test_with_no_captions_every_black_frame_is_the_same_object(self):
        cover = self._black().cover(0, 40, self.TRACKS)
        self.assertIs(cover[0][2](), cover[1][2]())

    def test_a_caption_is_laid_into_its_own_moments_frames_only(self):
        drawn = {"One": (4, 2, b"\xff" * 8, 54)}
        cover = self._black(drawn, {"a": "One"}).cover(0, 40, self.TRACKS)
        plain = pass2.framepipe.compose(64, 48)
        self.assertNotEqual(cover[0][2](), plain)      # a
        self.assertNotEqual(cover[1][2](), plain)      # a and b
        self.assertEqual(cover[2][2](), plain)         # b alone has nothing to say

    def test_a_description_changes_the_frame_only_inside_its_own_span(self):
        """The line under the reason (engine/describe.py): it splits a black stretch where the
        sentence changes and is never on a frame that is not black already."""
        drawn = {"One": (4, 2, b"\xff" * 8, 54), "Two men argue.": (4, 2, b"\x80" * 8, 54)}
        notes = [{"id": "d0001", "start_frame": 12, "end_frame": 18, "text": "Two men argue."},
                 {"id": "d0002", "start_frame": 32, "end_frame": 38, "text": "Two men argue."}]
        b = pass2.BlackFrames((64, 48), (64, 48, 0, 0),
                              {"a": "One", "d0001": "Two men argue.", "d0002": "Two men argue."},
                              drawn, 573, notes=notes)
        cover = b.cover(0, 40, self.TRACKS)
        self.assertEqual([(lo, hi) for lo, hi, _f in cover],
                         [(10, 12), (12, 15), (15, 18), (18, 20), (20, 30)])
        self.assertNotEqual(cover[0][2](), cover[1][2]())  # the sentence arrives at frame 12
        self.assertEqual(cover[0][2](), cover[3][2]())     # and is gone at 18: the reason alone
        plain = pass2.framepipe.compose(64, 48)
        for _lo, _hi, frame in cover:
            self.assertEqual(len(frame()), len(plain))
        self.assertEqual(max(hi for _lo, hi, _f in cover), 30)   # the note at 32-38 covers nothing

    def test_only_a_few_frames_are_kept(self):
        b = self._black({"t%d" % i: (2, 1, b"\xff\xff", 54) for i in range(6)},
                        {"m%d" % i: "t%d" % i for i in range(6)})
        for i in range(6):
            b.frame(("m%d" % i,))
        self.assertLessEqual(len(b._made), pass2.BlackFrames.KEEP)


class DrawCaptionsTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d, True)

    def test_nothing_to_say_asks_the_worker_nothing(self):
        from unittest import mock
        with mock.patch.object(pass2.worker, "run_caption") as run:
            self.assertEqual(pass2.draw_captions({}, (3840, 2160, 0, 0), self.d), ({}, ""))
        run.assert_not_called()

    def test_no_font_is_no_captions_and_a_reason_never_a_failed_render(self):
        from unittest import mock
        with mock.patch.object(pass2.captions, "font_path", return_value=None):
            drawn, why = pass2.draw_captions({"a": "One"}, (3840, 2160, 0, 0), self.d)
        self.assertEqual(drawn, {})
        self.assertIn("no font", why)

    def test_a_worker_that_fails_gives_its_reason(self):
        from unittest import mock
        with mock.patch.object(pass2.worker, "run_caption", return_value=(False, "no PIL")):
            drawn, why = pass2.draw_captions({"a": "One"}, (3840, 2160, 0, 0), self.d,
                                             font="/f.ttf")
        self.assertEqual((drawn, why), ({}, "no PIL"))

    def test_the_workers_lines_come_back_keyed_by_their_text(self):
        from unittest import mock

        def fake(spec_path, out_json, abort=None):
            with open(spec_path) as f:
                spec = json.load(f)
            res = []
            for it in spec["items"]:
                pgm = os.path.join(self.d, it["id"] + ".pgm")
                with open(pgm, "wb") as f:
                    f.write(b"P5\n3 1\n255\n\x00\x80\xff")
                res.append({"id": it["id"], "pgm": pgm, "w": 3, "h": 1, "size": 40})
            with open(out_json, "w") as f:
                json.dump({"results": res}, f)
            return True, out_json

        with mock.patch.object(pass2.worker, "run_caption", side_effect=fake):
            drawn, why = pass2.draw_captions({"a": "One", "b": "One", "c": "Two"},
                                             (3840, 2160, 0, 0), self.d, font="/f.ttf")
        self.assertEqual(why, "")
        self.assertEqual(sorted(drawn), ["One", "Two"])
        self.assertEqual(drawn["One"], (3, 1, b"\x00\x80\xff", 40))

    def test_a_line_the_worker_skipped_is_reported(self):
        from unittest import mock

        def fake(spec_path, out_json, abort=None):
            with open(out_json, "w") as f:
                json.dump({"results": []}, f)
            return True, out_json

        with mock.patch.object(pass2.worker, "run_caption", side_effect=fake):
            drawn, why = pass2.draw_captions({"a": "One"}, (3840, 2160, 0, 0), self.d,
                                             font="/f.ttf")
        self.assertEqual(drawn, {})
        self.assertIn("not drawn", why)


class TheDecodeOnRealFfmpeg(unittest.TestCase):
    """Which frames the render's decode hands on, on this machine's ffmpeg."""

    def setUp(self):
        import tempfile
        import versions
        if not (versions.FFMPEG and os.path.exists(versions.FFMPEG)):
            self.skipTest("needs ffmpeg")
        self.ff = versions.FFMPEG
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d, True)
        self.src = os.path.join(self.d, "s.mkv")
        # What a film is: 24000/1001, Matroska (so every timestamp is a whole millisecond),
        # and more than one stream.
        r = subprocess.run([self.ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc2=size=320x180:rate=24000/1001,format=yuv420p10le",
                            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                            "-frames:v", "60", "-shortest", "-c:v", "ffv1", "-c:a", "pcm_s16le",
                            self.src], capture_output=True)
        if r.returncode != 0:
            self.skipTest("this ffmpeg cannot write the lossless test source")

    def _frames(self, cmd):
        import hashlib
        raw = subprocess.run(cmd, capture_output=True).stdout
        n = pass2.framepipe.frame_size(320, 180) + 6
        body = raw[raw.index(b"\n") + 1:]
        return [hashlib.md5(body[i * n + 6:(i + 1) * n]).hexdigest() for i in range(len(body) // n)]

    def test_every_stretch_is_the_sources_own_frames_in_order(self):
        """Live-caught 2026-12-28 on Drive (check of the whole edition, frame 77809): the frame
        after a black screen was the hidden shot's last frame. The decode starts half a frame
        before its first frame (timing.seek_seconds), which is exactly where ffmpeg's
        constant-rate clock rounds: a timestamp that Matroska rounded UP to its millisecond
        tipped it over and the frame went out twice. MEASURED here on this very file before
        the fix: 29 of 99 starting frames, always at the fourth frame."""
        rate = "24000/1001"
        ref = self._frames([self.ff, "-nostdin", "-v", "error", "-i", self.src, "-map", "0:v:0",
                            "-fps_mode", "passthrough", "-pix_fmt", "yuv420p10le", "-strict",
                            "-1", "-f", "yuv4mpegpipe", "-"])
        self.assertEqual(len(ref), 60)
        self.assertEqual(len(set(ref)), 60)
        wrong = []
        for a in range(1, 25):
            cmd = render.build_seg_decode_command(self.ff, self.src,
                                                  timing.seek_seconds(a, rate), 8)
            if self._frames(cmd) != ref[a:a + 8]:
                wrong.append(a)
        self.assertEqual(wrong, [])


class EncodeSegmentOnRealTools(unittest.TestCase):
    """The pipe itself: ffmpeg decode -> frame swap -> x265, on this machine's binaries."""

    def setUp(self):
        import tempfile
        import versions
        for tool in (versions.FFMPEG, versions.X265):
            if not (tool and os.path.exists(tool)):
                self.skipTest("needs ffmpeg and x265")
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d, True)
        self.src = os.path.join(self.d, "s.mkv")
        r = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc2=size=320x180:rate=25,format=yuv420p10le", "-frames:v", "30",
                            "-c:v", "ffv1", self.src], capture_output=True)
        if r.returncode != 0:
            self.skipTest("this ffmpeg cannot write the lossless test source")

    def _luma_means(self, hevc):
        import versions
        import numpy as np
        raw = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", hevc, "-pix_fmt",
                              "yuv420p10le", "-strict", "-1", "-f", "yuv4mpegpipe", "-"],
                             capture_output=True).stdout
        n = pass2.framepipe.frame_size(320, 180)
        body = raw[raw.index(b"\n") + 1:]
        out = []
        for i in range(len(body) // (n + 6)):
            y = np.frombuffer(body[i * (n + 6) + 6:i * (n + 6) + 6 + 320 * 180 * 2], dtype="<u2")
            out.append((int(y.min()), int(y.max())))
        return out

    def test_covered_frames_come_out_black_and_only_those(self):
        out = os.path.join(self.d, "seg.hevc")
        black = pass2.framepipe.compose(320, 180)
        ok, why = pass2.encode_segment(self.src, 0, 30, None, out, "25/1", [(10, 20, black)],
                                       (320, 180), None, None)
        self.assertTrue(ok, why)
        self.assertIn("10 covered", why)
        frames = self._luma_means(out)
        self.assertEqual(len(frames), 30)
        for i, (lo, hi) in enumerate(frames):
            if 10 <= i < 20:
                self.assertTrue(56 <= lo and hi <= 72, "frame %d is not black: %d..%d" % (i, lo, hi))
            else:
                self.assertGreater(hi - lo, 200, "frame %d lost its picture" % i)

    def test_a_box_is_painted_by_frame_number_and_the_rest_of_the_picture_stays(self):
        import numpy as np
        import versions
        out = os.path.join(self.d, "seg.hevc")
        boxes = {n: [(20 + 10 * n, 40, 100 + 10 * n, 100)] for n in range(12, 18)}
        ok, why = pass2.encode_segment(self.src, 0, 30, None, out, "25/1", [], (320, 180), None, None, boxes=boxes)
        self.assertTrue(ok, why)
        self.assertEqual(len(self._luma_means(out)), 30)

        def luma(path):
            raw = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", path, "-pix_fmt", "yuv420p10le", "-fps_mode",
                                  "passthrough", "-f", "rawvideo", "-"], capture_output=True).stdout
            return np.frombuffer(raw, dtype="<u2").reshape(-1, 270, 320)[:, :180].astype(int)
        for n, (was, now) in enumerate(zip(luma(self.src), luma(out))):
            off = np.ones((180, 320), bool)
            for x0, y0, x1, y1 in boxes.get(n, []):
                self.assertLess(abs(now[y0 + 4:y1 - 4, x0 + 4:x1 - 4] - 64).max(), 16, n)
                self.assertGreater(abs(was[y0:y1, x0:x1] - 64).mean(), 100, n)
                off[y0 - 8:y1 + 8, x0 - 8:x1 + 8] = False
            self.assertLess(abs(now - was)[off].mean(), 12, n)

    def test_a_missing_source_is_reported_as_the_decode_not_as_x265(self):
        out = os.path.join(self.d, "seg.hevc")
        ok, why = pass2.encode_segment(os.path.join(self.d, "gone.mkv"), 0, 30, None, out,
                                       "25/1", [], (320, 180), None, None)
        self.assertFalse(ok)
        self.assertIn("decode failed", why)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(out + ".part"))

    def test_the_wrong_picture_size_is_refused(self):
        out = os.path.join(self.d, "seg.hevc")
        ok, why = pass2.encode_segment(self.src, 0, 30, None, out, "25/1", [], (640, 360),
                                       None, None)
        self.assertFalse(ok)
        self.assertIn("320x180", why)
        self.assertFalse(os.path.exists(out))

