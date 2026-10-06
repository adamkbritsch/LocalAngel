"""The tile tier. Pure geometry plus one composition test, so none of it needs onnxruntime."""

import unittest

import persons as pp
import tiles as tl


class TileRects(unittest.TestCase):
    def test_every_pixel_is_inside_some_tile(self):
        """TOTALITY IS THE POINT. The tier exists because another one silently declines to look at
        36.7% of frames; a grid with a gap would reintroduce the same failure at a smaller scale,
        and a gap of a few pixels down the middle of a 4K frame is not something an eye would catch
        in a review."""
        for w, h, cols, rows in ((3840, 1600, 3, 3), (1920, 1080, 3, 3), (1920, 1080, 2, 2),
                                 (1280, 720, 4, 2), (101, 97, 3, 3)):
            rects = tl.tile_rects(w, h, cols, rows)
            covered = [[False] * w for _ in range(h)]
            for x, y, tw, th in rects:
                for yy in range(y, y + th):
                    for xx in range(x, x + tw):
                        covered[yy][xx] = True
            missing = [(xx, yy) for yy in range(h) for xx in range(w) if not covered[yy][xx]]
            self.assertEqual(missing, [], "%dx%d grid %dx%d left %d pixel(s) uncovered"
                                         % (w, h, cols, rows, len(missing)))

    def test_no_tile_leaves_the_frame(self):
        for x, y, tw, th in tl.tile_rects(3840, 1600):
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x + tw, 3840)
            self.assertLessEqual(y + th, 1600)

    def test_the_grid_has_as_many_tiles_as_the_grid(self):
        self.assertEqual(len(tl.tile_rects(1920, 1080, 3, 3)), 9)
        self.assertEqual(len(tl.tile_rects(1920, 1080, 2, 2)), 4)

    def test_neighbours_overlap(self):
        """A subject on a seam is clipped in both neighbours, and a clipped body part is a different
        object to the detector than a whole one."""
        rects = tl.tile_rects(1200, 900, 3, 3, overlap=0.15)
        first, second = rects[0], rects[1]
        self.assertGreater(first[0] + first[2], second[0],
                           "tile 1 must reach past where tile 2 begins")

    def test_zero_overlap_still_covers_everything(self):
        rects = tl.tile_rects(900, 600, 3, 3, overlap=0.0)
        self.assertEqual(len(rects), 9)
        self.assertEqual(sum(tw * th for _x, _y, tw, th in rects), 900 * 600)

    def test_a_tile_smaller_than_the_detector_input_is_still_a_tile(self):
        """Not an error. A 2.3x downscale is the point on a 4K frame; on a small frame the tiles are
        simply upscaled by the letterbox, which is what the whole-frame pass already does."""
        self.assertEqual(len(tl.tile_rects(300, 200, 3, 3)), 9)

    def test_degenerate_inputs_produce_no_tiles_rather_than_raising(self):
        for args in ((0, 100), (100, 0), (-5, 100)):
            self.assertEqual(tl.tile_rects(*args), [])
        self.assertEqual(tl.tile_rects(100, 100, 0, 3), [])


class Offsets(unittest.TestCase):
    def test_a_box_comes_back_in_frame_pixels(self):
        self.assertEqual(tl.offset_to_frame([10, 20, 30, 40], (100, 200, 640, 480)),
                         [110, 220, 30, 40])

    def test_a_box_in_the_first_tile_is_unmoved(self):
        self.assertEqual(tl.offset_to_frame([1, 2, 3, 4], (0, 0, 640, 480)), [1, 2, 3, 4])


class FaceSuppression(unittest.TestCase):
    """The tile tier's measured failure: a face cut into pieces read as genitalia or breasts."""

    FACE = [100, 100, 200, 200]

    def test_an_explicit_box_mostly_inside_a_face_is_dropped(self):
        d = {"class": "FEMALE_GENITALIA_EXPOSED", "score": 0.6, "box": [150, 150, 40, 40]}
        kept, dropped = tl.suppress_on_faces([d], [self.FACE])
        self.assertEqual((kept, dropped), ([], 1))

    def test_a_box_that_only_grazes_a_face_is_kept(self):
        """A breast below a chin overlaps the face box at its edge; that is not a face."""
        d = {"class": "FEMALE_BREAST_EXPOSED", "score": 0.4, "box": [100, 280, 100, 100]}
        self.assertAlmostEqual(tl.fraction_inside(d["box"], self.FACE), 0.2)
        kept, dropped = tl.suppress_on_faces([d], [self.FACE])
        self.assertEqual((len(kept), dropped), (1, 0))

    def test_faces_and_non_explicit_labels_pass_through(self):
        rows = [{"class": "FACE_FEMALE", "score": 0.9, "box": list(self.FACE)},
                {"class": "BELLY_EXPOSED", "score": 0.5, "box": [150, 150, 20, 20]}]
        kept, dropped = tl.suppress_on_faces(rows, [self.FACE])
        self.assertEqual((len(kept), dropped), (2, 0))

    def test_no_faces_means_nothing_is_dropped(self):
        d = {"class": "BUTTOCKS_EXPOSED", "score": 0.3, "box": [0, 0, 10, 10]}
        self.assertEqual(tl.suppress_on_faces([d], []), ([d], 0))

    def test_rows_from_a_detections_file_use_the_label_key(self):
        d = {"label": "ANUS_EXPOSED", "score": 0.3, "box": [0.11, 0.11, 0.02, 0.02]}
        kept, dropped = tl.suppress_on_faces([d], [[0.1, 0.1, 0.1, 0.1]], key="label")
        self.assertEqual(dropped, 1)

    def test_a_degenerate_box_is_never_inside_anything(self):
        self.assertEqual(tl.fraction_inside([5, 5, 0, 0], self.FACE), 0.0)


class DetectTiles(unittest.TestCase):
    """`detect` is injected, so this runs the real geometry against a stub detector."""

    def _img(self, w, h):
        try:
            import numpy as np
        except ImportError:                       # pragma: no cover
            self.skipTest("numpy unavailable")
        return np.zeros((h, w, 3), dtype="uint8")

    def test_each_tile_is_offered_to_the_detector_and_boxes_come_back_in_frame_space(self):
        seen = []

        def fake_detect(_sess, sub, _labels, _floor, _size, exclusive_group=None):
            h, w = sub.shape[:2]
            seen.append((w, h))
            # One detection at the tile's own origin, so a failure to offset is visible.
            return [{"class": "FEMALE_BREAST_EXPOSED", "score": 0.5, "box": [0, 0, 10, 10]}]

        dets, ran = tl.detect_tiles(None, self._img(1200, 900), fake_detect, [], None, 640,
                                   cols=3, rows=3)
        self.assertEqual(ran, 9)
        self.assertEqual(len(seen), 9)
        origins = sorted((d["box"][0], d["box"][1]) for d in dets)
        self.assertEqual(len(set(origins)), 9, "every tile's box must land at its own offset")
        self.assertEqual(origins[0], (0, 0))

    def test_an_empty_image_runs_nothing(self):
        dets, ran = tl.detect_tiles(None, None, None, [], None, 640)
        self.assertEqual((dets, ran), ([], 0))


class MergeChaining(unittest.TestCase):
    """merge_tiers is called twice now — person onto frame, then tile onto that result."""

    def test_a_second_merge_does_not_relabel_the_first_tier(self):
        """THE REGRESSION GUARDED HERE. merge_tiers used to stamp its base list "frame"
        unconditionally, so merging tiles onto an already-merged list would have reported every
        person-tier detection as a whole-frame one — and `by_tier` would have claimed the crop tier
        found nothing at all."""
        frame = [{"class": "A", "score": 0.4, "box": [0, 0, 10, 10]}]
        crop = [{"class": "B", "score": 0.6, "box": [100, 100, 10, 10]}]
        merged = pp.merge_tiers(frame, crop)
        self.assertEqual(sorted(d["tier"] for d in merged), ["frame", "person"])

        tile = [{"class": "C", "score": 0.7, "box": [200, 200, 10, 10]}]
        again = pp.merge_tiers(merged, tile, tier="tile")
        self.assertEqual(sorted(d["tier"] for d in again), ["frame", "person", "tile"])

    def test_a_tile_detection_beating_a_person_one_takes_the_tile_tier(self):
        base = pp.merge_tiers([], [{"class": "A", "score": 0.3, "box": [0, 0, 10, 10]}])
        out = pp.merge_tiers(base, [{"class": "A", "score": 0.9, "box": [0, 0, 10, 10]}],
                             tier="tile")
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["tier"], out[0]["score"]), ("tile", 0.9))

    def test_a_weaker_tile_detection_does_not_steal_the_tier(self):
        base = pp.merge_tiers([], [{"class": "A", "score": 0.9, "box": [0, 0, 10, 10]}])
        out = pp.merge_tiers(base, [{"class": "A", "score": 0.3, "box": [0, 0, 10, 10]}],
                             tier="tile")
        self.assertEqual((out[0]["tier"], out[0]["score"]), ("person", 0.9))


if __name__ == "__main__":
    unittest.main()
