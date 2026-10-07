"""Whole-body covers with the face cut out. Each test names the wrong picture it prevents."""

import unittest

import bodymask as bm


def area(rects):
    return sum(r[2] * r[3] for r in rects)


class SubtractTests(unittest.TestCase):
    def test_a_face_inside_the_body_leaves_a_hole_and_covers_everything_else(self):
        body, face = (0.0, 0.0, 1.0, 1.0), (0.4, 0.1, 0.2, 0.2)
        rects = bm.subtract(body, [face])
        self.assertAlmostEqual(area(rects), 1.0 - 0.04)
        for r in rects:
            self.assertEqual(bm.intersect(r, face), None, "no strip may cover the face")

    def test_a_face_overlapping_the_body_edge_still_wins(self):
        """'if the black rectangle naturally overlaps the face, the face takes priority'"""
        body, face = (0.2, 0.3, 0.4, 0.6), (0.3, 0.2, 0.2, 0.2)    # face pokes out of the top
        rects = bm.subtract(body, [face])
        self.assertAlmostEqual(area(rects), 0.24 - 0.2 * 0.1)
        self.assertTrue(all(bm.intersect(r, face) is None for r in rects))

    def test_two_faces_two_holes(self):
        body = (0.0, 0.0, 1.0, 1.0)
        faces = [(0.1, 0.1, 0.1, 0.1), (0.7, 0.5, 0.1, 0.2)]
        rects = bm.subtract(body, faces)
        self.assertAlmostEqual(area(rects), 1.0 - 0.01 - 0.02)
        self.assertTrue(all(bm.intersect(r, f) is None for r in rects for f in faces))

    def test_strips_never_overlap_each_other(self):
        rects = bm.subtract((0.0, 0.0, 1.0, 1.0), [(0.1, 0.1, 0.3, 0.3), (0.2, 0.3, 0.3, 0.3)])
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                self.assertIsNone(bm.intersect(a, b))

    def test_no_face_on_the_body_is_the_body(self):
        self.assertEqual(bm.subtract((0.1, 0.1, 0.2, 0.2), [(0.8, 0.8, 0.1, 0.1)]),
                         [(0.1, 0.1, 0.2, 0.2)])


class BodyTests(unittest.TestCase):
    PEOPLE = [(0.0, 0.0, 0.3, 1.0), (0.5, 0.1, 0.4, 0.9)]

    def test_a_detection_belongs_to_the_person_who_holds_it(self):
        self.assertEqual(bm.body_for((0.6, 0.5, 0.1, 0.1), self.PEOPLE), (0.5, 0.1, 0.4, 0.9))

    def test_the_smaller_person_wins_when_two_both_hold_it(self):
        people = [(0.0, 0.0, 1.0, 1.0), (0.4, 0.4, 0.3, 0.3)]
        self.assertEqual(bm.body_for((0.45, 0.45, 0.1, 0.1), people), (0.4, 0.4, 0.3, 0.3))

    def test_no_person_holding_it_means_no_body_never_a_guess(self):
        """The blind spots are exactly the frames with no person box; the cover then falls back to
        the detection's own padded box rather than an invented body."""
        self.assertIsNone(bm.body_for((0.35, 0.5, 0.1, 0.1), self.PEOPLE))


class FaceMergeTests(unittest.TestCase):
    def test_duplicate_boxes_on_one_face_become_one(self):
        """Vision returned two overlapping rectangles for one face on Herogasm frame 1224."""
        faces = [(0.48, 0.217, 0.217, 0.52), (0.498, 0.203, 0.209, 0.501)]
        self.assertEqual(len(bm.merge_faces(faces)), 1)

    def test_two_people_keep_two_faces(self):
        self.assertEqual(len(bm.merge_faces([(0.1, 0.1, 0.05, 0.1), (0.6, 0.4, 0.03, 0.07)])), 2)


class AttachTests(unittest.TestCase):
    def test_a_nudity_moment_gets_bodies_and_the_faces_on_them(self):
        m = {"id": "m1", "category": "nudity", "start_frame": 0, "end_frame": 48,
             "observations": [[12, 0.6, 0.5, 0.1, 0.1], [24, 0.6, 0.52, 0.1, 0.1]]}
        people = {12: [(0.5, 0.1, 0.4, 0.9)], 24: [(0.5, 0.12, 0.4, 0.88)]}
        faces = {12: [(0.62, 0.12, 0.08, 0.12), (0.05, 0.1, 0.05, 0.1)], 36: [(0.63, 0.13, 0.08, 0.12)]}
        bm.attach([m], people, faces)
        self.assertEqual([b[0] for b in m["bodies"]], [12, 24])
        self.assertEqual(m["bodies"][0][1:], [0.5, 0.1, 0.4, 0.9])
        self.assertEqual(sorted(f[0] for f in m["faces"]), [12, 36],
                         "the face on the other side of the room is not on this body")

    def test_language_and_unlocalised_moments_are_left_alone(self):
        lang = {"id": "l", "category": "language", "start_frame": 0, "end_frame": 10}
        bm.attach([lang], {}, {})
        self.assertNotIn("bodies", lang)


class HoleTrackTests(unittest.TestCase):
    def test_one_face_seen_twice_is_one_hole_held_around_its_samples(self):
        holes = bm.hole_tracks([[12, 0.4, 0.1, 0.1, 0.1], [24, 0.42, 0.1, 0.1, 0.1]], 0, 60, stride=12)
        self.assertEqual(len(holes), 1)
        self.assertEqual((holes[0]["start_frame"], holes[0]["end_frame"]), (6, 31))

    def test_faces_far_apart_are_separate_holes(self):
        holes = bm.hole_tracks([[12, 0.1, 0.1, 0.1, 0.1], [12, 0.7, 0.1, 0.1, 0.1]], 0, 60, stride=12)
        self.assertEqual(len(holes), 2)


class ExpandTests(unittest.TestCase):
    def _track(self, holes):
        return {"id": "m1", "start_frame": 0, "end_frame": 48, "escalated_to_blackout": False,
                "keyframes": [{"frame": 0, "x": 0.2, "y": 0.1, "w": 0.4, "h": 0.8}],
                "holes": holes}

    def test_a_track_without_holes_is_untouched(self):
        t = self._track([])
        self.assertEqual(bm.expand([t]), [t])

    def test_a_holed_track_becomes_strips_that_never_cover_the_face(self):
        hole = {"start_frame": 0, "end_frame": 48,
                "keyframes": [{"frame": 0, "x": 0.35, "y": 0.1, "w": 0.1, "h": 0.15}]}
        subs = bm.expand([self._track([hole])])
        self.assertGreater(len(subs), 1)
        self.assertEqual(subs[0]["id"], "m1", "the first strip keeps the moment's id (and its caption)")
        face = (0.35, 0.1, 0.1, 0.15)
        for s in subs:
            for k in s["keyframes"]:
                if not k.get("hidden"):
                    self.assertIsNone(bm.intersect((k["x"], k["y"], k["w"], k["h"]), face))

    def test_a_face_that_leaves_lets_the_cover_close_up(self):
        hole = {"start_frame": 0, "end_frame": 24,
                "keyframes": [{"frame": 0, "x": 0.35, "y": 0.1, "w": 0.1, "h": 0.15}]}
        subs = bm.expand([self._track([hole])])
        at24 = [k for s in subs for k in s["keyframes"] if k["frame"] == 24 and not k.get("hidden")]
        self.assertAlmostEqual(sum(k["w"] * k["h"] for k in at24), 0.4 * 0.8)

    def test_a_nipple_next_to_the_face_stays_covered_but_its_padding_does_not_eat_the_face(self):
        """User-dictated 2026-10-06: "exposed nudity should never happen in the face's priority
        cutout (if a nipple is visible just around the face, that should be blacked out)" — and "the
        boosted sized black boxes around the specific nudity areas shouldn't overlap close to the
        face". The part's core is painted over the face hole; its padding is cut by it."""
        t = self._track([{"start_frame": 0, "end_frame": 48,
                          "keyframes": [{"frame": 0, "x": 0.35, "y": 0.1, "w": 0.1, "h": 0.15}]}])
        core = (0.40, 0.22, 0.03, 0.03)             # the nipple, just inside the face hole's edge
        padded = (0.37, 0.17, 0.09, 0.13)           # its 35% padding reaches well into the face
        t["cores"] = [{"start_frame": 0, "end_frame": 48,
                       "keyframes": [{"frame": 0, "x": core[0], "y": core[1], "w": core[2], "h": core[3]}]}]
        t["parts"] = [{"start_frame": 0, "end_frame": 48,
                       "keyframes": [{"frame": 0, "x": padded[0], "y": padded[1], "w": padded[2], "h": padded[3]}]}]
        self.assertTrue(bm.paints(t, 10, (0.415, 0.235)), "the nipple is covered")
        self.assertFalse(bm.paints(t, 10, (0.38, 0.18)), "the padding does not cover the face")
        self.assertTrue(bm.paints(t, 10, (0.40, 0.29)), "the padding below the face is still painted")
        subs = bm.expand([t])
        drawn = [(k["x"], k["y"], k["w"], k["h"]) for s in subs for k in s["keyframes"]
                 if k["frame"] == 0 and not k.get("hidden")]
        self.assertIn(core, drawn, "the renderer draws the core over the cut-out")

    def test_a_blackout_keeps_faces_visible_too(self):
        t = self._track([{"start_frame": 0, "end_frame": 48,
                          "keyframes": [{"frame": 0, "x": 0.4, "y": 0.1, "w": 0.1, "h": 0.1}]}])
        t["escalated_to_blackout"] = True
        t["keyframes"] = []
        subs = bm.expand([t])
        cover = [k for s in subs for k in s["keyframes"] if k["frame"] == 0 and not k.get("hidden")]
        self.assertAlmostEqual(sum(k["w"] * k["h"] for k in cover), 1.0 - 0.01)
        self.assertTrue(all(not s["escalated_to_blackout"] for s in subs))


if __name__ == "__main__":
    unittest.main()
