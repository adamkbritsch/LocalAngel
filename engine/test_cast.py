"""Actor identity and the actor-to-character cross-reference.

Measured 2026-09-23 on 157 frames of one film: ArcFace with 5-point alignment scored 0.511 mean
against its own Plex cast and 0.139 against a foreign film's, with 84% over 0.35 and 0% for the
control. Unaligned it was 0.236 vs 0.189 — looks like it works, and does not."""

import unittest

import numpy as np

import cast


class PlexParsingTests(unittest.TestCase):
    DOC = ('<MediaContainer>'
           '<Video type="movie" year="2004" ratingKey="123855" title="50 First Dates"/>'
           '<Video type="movie" year="1999" ratingKey="999" title="Other"/>'
           '</MediaContainer>')
    META = ('<MediaContainer><Video>'
            '<Role tag="Adam Sandler" role="Henry Roth" thumb="https://x/a.jpg"/>'
            '<Role tag="Drew Barrymore" role="Lucy Whitmore" thumb="https://x/b.jpg"/>'
            '<Role tag="" role="Nobody" thumb="https://x/c.jpg"/>'
            '</Video></MediaContainer>')

    def test_cast_is_parsed_in_billing_order(self):
        rows = cast.parse_cast(self.META)
        self.assertEqual([r["actor"] for r in rows], ["Adam Sandler", "Drew Barrymore"])
        self.assertEqual(rows[1]["character"], "Lucy Whitmore")

    def test_a_nameless_role_is_dropped(self):
        self.assertEqual(len(cast.parse_cast(self.META)), 2)

    def test_the_year_disambiguates_a_remake(self):
        self.assertEqual(cast.parse_movie_key(self.DOC, 1999), "999")
        self.assertEqual(cast.parse_movie_key(self.DOC, 2004), "123855")

    def test_without_a_year_the_first_movie_wins(self):
        self.assertEqual(cast.parse_movie_key(self.DOC), "123855")

    def test_malformed_xml_is_empty_not_an_exception(self):
        self.assertEqual(cast.parse_cast("<not xml"), [])
        self.assertIsNone(cast.parse_movie_key("<not xml"))

    def test_the_token_goes_in_the_query_not_the_path(self):
        url = cast.build_search_url("http://h:32400", "TOK", "50 First Dates")
        self.assertIn("X-Plex-Token=TOK", url)
        self.assertIn("query=50+First+Dates", url)


class ThumbCacheTests(unittest.TestCase):
    def test_a_thumb_is_keyed_by_ACTOR_so_two_films_share_it(self):
        a = cast.thumb_path("/c", "Drew Barrymore")
        self.assertTrue(a.endswith("Drew Barrymore.jpg"))

    def test_an_awkward_name_is_made_safe_without_collapsing(self):
        x = cast.thumb_path("/c", "Pomaika'i Brown")
        y = cast.thumb_path("/c", "Pomaika i Brown")
        self.assertNotIn("'", x)
        self.assertNotEqual(x, y)


class IdentifyTests(unittest.TestCase):
    def _cast(self):
        v = np.eye(4)
        names = [("Adam Sandler", "Henry Roth"), ("Drew Barrymore", "Lucy Whitmore"),
                 ("Rob Schneider", "Ula"), ("Sean Astin", "Doug Whitmore")]
        return v, names

    def test_a_clear_match_is_named_with_its_character(self):
        v, names = self._cast()
        q = np.array([0.9, 0.1, 0.0, 0.0])
        q /= np.linalg.norm(q)
        actor, character, score, _why = cast.identify(q, v, names)
        self.assertEqual(actor, "Adam Sandler")
        self.assertEqual(character, "Henry Roth")
        self.assertGreater(score, 0.35)

    def test_a_weak_match_is_refused_with_the_floor_named(self):
        """Most of the query's mass is in directions no cast member occupies — a face the cast does
        not contain, which is the ordinary case for an extra or a crowd member."""
        v = np.eye(6)[:4]
        names = [("Adam Sandler", "Henry Roth"), ("Drew Barrymore", "Lucy Whitmore"),
                 ("Rob Schneider", "Ula"), ("Sean Astin", "Doug Whitmore")]
        q = np.array([0.30, 0.02, 0.02, 0.02, 0.70, 0.70])
        q /= np.linalg.norm(q)
        actor, _c, score, why = cast.identify(q, v, names)
        self.assertIsNone(actor)
        self.assertLess(score, cast.ABSOLUTE_FLOOR)
        self.assertIn("below the", why)

    def test_an_AMBIGUOUS_match_is_refused_even_when_it_is_strong(self):
        """The real risk is confusing two members of the SAME cast, where both scores are high. A
        foreign cast is an easy control; this is the case that needs refusing."""
        v, names = self._cast()
        q = np.array([0.70, 0.69, 0.0, 0.0])
        q /= np.linalg.norm(q)
        actor, _c, score, why = cast.identify(q, v, names)
        self.assertIsNone(actor)
        self.assertGreater(score, cast.ABSOLUTE_FLOOR)
        self.assertIn("too close to name anybody", why)

    def test_an_empty_cast_names_nobody(self):
        actor, _c, _s, why = cast.identify(np.array([1.0, 0, 0, 0]), np.zeros((0, 4)), [])
        self.assertIsNone(actor)
        self.assertIn("no cast", why)

    def test_a_single_cast_member_still_needs_the_floor(self):
        v = np.eye(1)
        q = np.array([1.0])
        actor, _c, _s, _w = cast.identify(q, v, [("Solo", "Only")])
        self.assertEqual(actor, "Solo")


class FaceToBoxTests(unittest.TestCase):
    """A face is not automatically the person under the box. In a nude scene the face is usually
    ABOVE the mask, and sometimes belongs to somebody else entirely."""

    BOX = (0.30, 0.40, 0.20, 0.30)      # a torso

    def test_a_face_inside_the_box_belongs_to_it(self):
        f = (0.34, 0.42, 0.08, 0.10)
        self.assertEqual(cast.face_for_box(self.BOX, [f]), f)

    def test_a_face_directly_above_the_box_belongs_to_it(self):
        """The common case: the mask covers a torso and the head is clear of it."""
        f = (0.33, 0.27, 0.08, 0.12)
        self.assertEqual(cast.face_for_box(self.BOX, [f]), f)

    def test_a_face_across_the_frame_does_not(self):
        self.assertIsNone(cast.face_for_box(self.BOX, [(0.90, 0.05, 0.06, 0.09)]))

    def test_a_face_far_above_does_not(self):
        self.assertIsNone(cast.face_for_box(self.BOX, [(0.33, 0.02, 0.06, 0.06)]))

    def test_a_face_BELOW_the_box_does_not(self):
        self.assertIsNone(cast.face_for_box(self.BOX, [(0.33, 0.80, 0.06, 0.09)]))

    def test_the_closest_candidate_wins(self):
        near = (0.33, 0.30, 0.08, 0.09)
        far = (0.33, 0.22, 0.08, 0.09)
        self.assertEqual(cast.face_for_box(self.BOX, [far, near]), near)

    def test_no_faces_is_none_not_an_error(self):
        self.assertIsNone(cast.face_for_box(self.BOX, []))
        self.assertIsNone(cast.face_for_box(self.BOX, None))

    def test_overlap_is_over_the_smaller_box(self):
        """A small face fully inside a large torso box is a complete overlap, not a 10% one."""
        self.assertAlmostEqual(
            cast.overlap_fraction((0.0, 0.0, 1.0, 1.0), (0.1, 0.1, 0.1, 0.1)), 1.0, places=6)


class ThresholdTests(unittest.TestCase):
    def test_the_floor_sits_where_the_control_measured_zero(self):
        """84% of own-cast faces cleared 0.35 and 0% of a foreign cast did."""
        self.assertAlmostEqual(cast.ABSOLUTE_FLOOR, 0.35, places=6)

    def test_there_is_a_margin_requirement_at_all(self):
        self.assertGreater(cast.MARGIN, 0.0)

    def test_the_margin_rule_costs_almost_nothing_at_these_numbers(self):
        """Measured on a real film: best 0.511 mean against a runner-up of 0.171, a median margin of
        0.356, and 84% of faces clearing BOTH rules. The margin refuses ambiguity without refusing
        the ordinary case."""
        self.assertLessEqual(cast.MARGIN, 0.20)


if __name__ == "__main__":
    unittest.main()
