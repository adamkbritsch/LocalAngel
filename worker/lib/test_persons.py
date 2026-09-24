import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import persons


class Iou(unittest.TestCase):
    def test_identical_is_one(self):
        self.assertEqual(persons.iou([0, 0, 10, 10], [0, 0, 10, 10]), 1.0)

    def test_disjoint_is_zero(self):
        self.assertEqual(persons.iou([0, 0, 10, 10], [50, 50, 10, 10]), 0.0)

    def test_touching_edges_do_not_overlap(self):
        self.assertEqual(persons.iou([0, 0, 10, 10], [10, 0, 10, 10]), 0.0)

    def test_half_overlap(self):
        # 10x10 and 10x10 offset by 5 in x: intersection 50, union 150.
        self.assertAlmostEqual(persons.iou([0, 0, 10, 10], [5, 0, 10, 10]), 50 / 150.0)

    def test_zero_area_never_divides_by_zero(self):
        self.assertEqual(persons.iou([0, 0, 0, 0], [0, 0, 0, 0]), 0.0)


class RankPeople(unittest.TestCase):
    def test_largest_area_first(self):
        small = (0.0, 0.0, 0.05, 0.10, 0.9)
        big = (0.5, 0.5, 0.30, 0.40, 0.5)
        got = persons.rank_people([small, big], 1920, 1080)
        self.assertEqual(got[0], big)

    def test_drops_people_below_the_pixel_floor(self):
        # 0.01 of 1920 = 19 px on the short side, under MIN_CROP_SIDE.
        tiny = (0.0, 0.0, 0.01, 0.5, 0.9)
        self.assertEqual(persons.rank_people([tiny], 1920, 1080), [])

    def test_a_small_but_real_figure_survives(self):
        # This is the case the tier exists for: 0.03 of 1920 = 57 px wide.
        distant = (0.4, 0.3, 0.03, 0.08, 0.6)
        self.assertEqual(persons.rank_people([distant], 1920, 1080), [distant])

    def test_the_floor_is_measured_in_source_pixels_not_fractions(self):
        # The SAME normalised person is noise in a small frame and real in a large one, because the
        # crop only carries the pixels the frame actually has.
        p = (0.0, 0.0, 0.02, 0.06, 0.6)
        self.assertEqual(persons.rank_people([p], 640, 360), [])
        self.assertEqual(persons.rank_people([p], 3840, 2160), [p])

    def test_limit_caps_the_cost(self):
        people = [(i / 20.0, 0.0, 0.1, 0.5, 0.5) for i in range(20)]
        self.assertEqual(len(persons.rank_people(people, 1920, 1080, limit=8)), 8)


class OffsetToFrame(unittest.TestCase):
    def test_adds_the_crop_origin(self):
        self.assertEqual(persons.offset_to_frame([10, 20, 30, 40], (100, 200, 500, 600)),
                         [110, 220, 30, 40])

    def test_size_is_unchanged(self):
        box = persons.offset_to_frame([0, 0, 7, 9], (3, 4, 99, 99))
        self.assertEqual(box[2:], [7, 9])


def det(cls, box, score):
    return {"class": cls, "box": list(box), "score": score}


class MergeTiers(unittest.TestCase):
    def test_a_crop_only_finding_is_kept_as_the_person_tier(self):
        merged = persons.merge_tiers([], [det("FEMALE_BREAST_EXPOSED", (10, 10, 20, 20), 0.5)])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["tier"], "person")

    def test_the_whole_frame_tier_is_labelled_too(self):
        merged = persons.merge_tiers([det("BUTTOCKS_EXPOSED", (0, 0, 5, 5), 0.9)], [])
        self.assertEqual(merged[0]["tier"], "frame")

    def test_the_same_finding_seen_twice_is_one_detection(self):
        f = det("FEMALE_BREAST_EXPOSED", (100, 100, 50, 50), 0.40)
        c = det("FEMALE_BREAST_EXPOSED", (102, 101, 50, 50), 0.80)
        merged = persons.merge_tiers([f], [c])
        self.assertEqual(len(merged), 1)

    def test_the_higher_score_wins_and_brings_its_box(self):
        f = det("FEMALE_BREAST_EXPOSED", (100, 100, 50, 50), 0.40)
        c = det("FEMALE_BREAST_EXPOSED", (102, 101, 50, 50), 0.80)
        merged = persons.merge_tiers([f], [c])
        self.assertEqual(merged[0]["score"], 0.80)
        self.assertEqual(merged[0]["box"], [102, 101, 50, 50])
        self.assertEqual(merged[0]["tier"], "person")

    def test_a_weaker_crop_view_does_not_degrade_the_frame_view(self):
        f = det("FEMALE_BREAST_EXPOSED", (100, 100, 50, 50), 0.90)
        c = det("FEMALE_BREAST_EXPOSED", (101, 100, 50, 50), 0.30)
        merged = persons.merge_tiers([f], [c])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["score"], 0.90)
        self.assertEqual(merged[0]["tier"], "frame")

    def test_different_labels_on_one_region_are_not_merged(self):
        f = det("FEMALE_BREAST_COVERED", (100, 100, 50, 50), 0.6)
        c = det("FEMALE_BREAST_EXPOSED", (100, 100, 50, 50), 0.7)
        self.assertEqual(len(persons.merge_tiers([f], [c])), 2)

    def test_two_people_wearing_the_same_label_stay_two_detections(self):
        f = det("FEMALE_BREAST_EXPOSED", (100, 100, 50, 50), 0.6)
        c = det("FEMALE_BREAST_EXPOSED", (900, 100, 50, 50), 0.7)
        self.assertEqual(len(persons.merge_tiers([f], [c])), 2)

    def test_a_crop_matches_its_best_overlap_not_the_first_one(self):
        # BOTH frame detections clear the IoU floor against the crop (0.61 and 0.92), so taking the
        # first match would credit the wrong one and leave the real duplicate in the list.
        near = det("FEMALE_BREAST_EXPOSED", (100, 100, 50, 50), 0.10)
        nearer = det("FEMALE_BREAST_EXPOSED", (110, 100, 50, 50), 0.20)
        c = det("FEMALE_BREAST_EXPOSED", (112, 100, 50, 50), 0.90)
        self.assertGreater(persons.iou(near["box"], c["box"]), persons.MERGE_IOU)
        merged = persons.merge_tiers([near, nearer], [c])
        self.assertEqual(len(merged), 2)
        by_score = {round(m["score"], 2): m for m in merged}
        self.assertEqual(sorted(by_score), [0.10, 0.90])
        self.assertEqual(by_score[0.90]["box"], [112, 100, 50, 50])
        self.assertEqual(by_score[0.10]["box"], [100, 100, 50, 50])

    def test_the_input_lists_are_not_mutated(self):
        f = det("BUTTOCKS_EXPOSED", (0, 0, 5, 5), 0.5)
        persons.merge_tiers([f], [])
        self.assertNotIn("tier", f)


class DetectPersons(unittest.TestCase):
    """The composition, with the two impure collaborators injected."""

    class FakeImage(object):
        def __init__(self, w, h):
            self.shape = (h, w, 3)
            self.crops = []

        def __getitem__(self, key):
            ys, xs = key
            self.crops.append((xs.start, ys.start, xs.stop, ys.stop))
            sub = type(self)(xs.stop - xs.start, ys.stop - ys.start)
            sub.size = 1
            return sub

    def _crop_pixels(self, box, w, h, pad=0.0):
        x, y, bw, bh = box[:4]
        return (int(x * w), int(y * h), int(round((x + bw) * w)), int(round((y + bh) * h)))

    def test_boxes_come_back_in_frame_pixels(self):
        img = self.FakeImage(1920, 1080)

        def fake_detect(sess, bgr, labels, floor, size, exclusive_group=None):
            return [det("FEMALE_BREAST_EXPOSED", (5, 6, 10, 12), 0.7)]

        people = [(0.5, 0.25, 0.2, 0.5, 0.9)]
        found, ran = persons.detect_persons(None, img, people, fake_detect, self._crop_pixels,
                                            (), None, 640, pad=0.0)
        self.assertEqual(ran, 1)
        # crop origin is (960, 270), so the box shifts by exactly that.
        self.assertEqual(found[0]["box"], [965, 276, 10, 12])

    def test_no_people_means_no_inference_at_all(self):
        img = self.FakeImage(1920, 1080)
        calls = []

        def fake_detect(*a, **k):
            calls.append(1)
            return []

        found, ran = persons.detect_persons(None, img, [], fake_detect, self._crop_pixels,
                                            (), None, 640)
        self.assertEqual((found, ran, calls), ([], 0, []))

    def test_the_cost_ceiling_is_respected(self):
        img = self.FakeImage(1920, 1080)
        calls = []

        def fake_detect(*a, **k):
            calls.append(1)
            return []

        people = [(i / 20.0, 0.0, 0.05, 0.5, 0.5) for i in range(20)]
        _found, ran = persons.detect_persons(None, img, people, fake_detect, self._crop_pixels,
                                            (), None, 640, limit=3)
        self.assertEqual((ran, len(calls)), (3, 3))


class TierCounts(unittest.TestCase):
    def test_counts_by_tier(self):
        got = persons.tier_counts([{"tier": "frame"}, {"tier": "person"}, {"tier": "person"}])
        self.assertEqual(got, {"frame": 1, "person": 2})

    def test_an_untagged_detection_counts_as_the_frame_tier(self):
        self.assertEqual(persons.tier_counts([{}]), {"frame": 1})


if __name__ == "__main__":
    unittest.main()
