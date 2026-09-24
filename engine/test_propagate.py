"""Tests for propagate.py — one drag carried across a shot, without destroying an earlier one.

Two behaviours in here are worth more than the rest put together, because neither of them fails
loudly: propagation writing through a keyframe a human placed, and propagation reaching one frame
past a cut. There is no undo in this pipeline and no message either, so a regression in either is
found by watching the finished film."""

import unittest

import propagate
import tracks


STILL = (0.20, 0.30, 0.10, 0.10)


def make_track(keys, start=None, end=None, **extra):
    """A track in the shape tracks.build_track emits. `keys` is {frame: box}."""
    pairs = sorted((int(f), tuple(b)) for f, b in dict(keys).items())
    kfs = [{"frame": f, "x": b[0], "y": b[1], "w": b[2], "h": b[3],
            "interpolated": False, "manual": False} for f, b in pairs]
    t = {"id": "m0001", "label": "FEMALE_BREAST_EXPOSED", "keyframes": kfs,
         "start_frame": start if start is not None else (pairs[0][0] if pairs else 0),
         "end_frame": end if end is not None else ((pairs[-1][0] + 1) if pairs else 1),
         "escalated_to_blackout": False, "escalation_reason": None}
    t.update(extra)
    return t


def kf(track, frame):
    """The keyframe dict stored at `frame`, or None."""
    for k in track.get("keyframes") or []:
        if int(k["frame"]) == int(frame):
            return k
    return None


def stored(track, frame):
    """The stored box at `frame`, rounded as it is on disk."""
    k = kf(track, frame)
    return None if k is None else (k["x"], k["y"], k["w"], k["h"])


def shown(track, frame):
    """The box the renderer would draw at `frame`, rounded for comparison."""
    box = propagate.box_at(track.get("keyframes"), frame)
    return None if box is None else tuple(round(v, 5) for v in box)


class BoxAtTests(unittest.TestCase):
    """What the track shows. Every correction is measured against this, so an approximation here
    would put a small invisible error into every edit."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 100: (0.40, 0.30, 0.10, 0.10)}, end=101)

    def test_a_frame_that_is_a_keyframe_returns_that_box_exactly(self):
        """If box_at only approximated a keyframe, a translate delta computed at that frame would
        carry that approximation to every other keyframe in the shot."""
        self.assertEqual(shown(self.T, 0), (0.2, 0.3, 0.1, 0.1))
        self.assertEqual(shown(self.T, 100), (0.4, 0.3, 0.1, 0.1))

    def test_a_frame_between_two_keyframes_is_interpolated(self):
        """The renderer interpolates, so the editor has to agree with it rather than with the
        nearest stored keyframe."""
        self.assertEqual(shown(self.T, 50), (0.3, 0.3, 0.1, 0.1))

    def test_it_clamps_outside_the_range_rather_than_reporting_nothing(self):
        """densify extends the first box backwards and holds the last one; an editor that returned
        None here would refuse to measure a correction on a frame the mask is actually drawn on."""
        self.assertEqual(shown(self.T, -20), (0.2, 0.3, 0.1, 0.1))
        self.assertEqual(shown(self.T, 400), (0.4, 0.3, 0.1, 0.1))

    def test_a_track_with_no_keyframes_has_no_box(self):
        """An escalated blackout has no keyframes, and that is a real state rather than an error."""
        self.assertIsNone(propagate.box_at([], 10))

    def test_a_single_keyframe_holds_everywhere(self):
        t = make_track({30: STILL}, start=0, end=100)
        self.assertEqual(shown(t, 0), STILL)
        self.assertEqual(shown(t, 99), STILL)


class EditTests(unittest.TestCase):
    """The edited frame shows exactly what was drawn on it."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 100: (0.40, 0.30, 0.10, 0.10)}, end=101)
    DRAWN = (0.55, 0.62, 0.12, 0.09)

    def test_the_edited_frame_gets_exactly_the_box_that_was_drawn(self):
        """A propagation scheme that adjusts the edited frame fights the person using it: he drags,
        the box lands somewhere else, and the only way to learn where it will land is to try."""
        out, rep = propagate.edit(self.T, 50, self.DRAWN)
        self.assertTrue(rep["ok"])
        self.assertEqual(stored(out, 50), self.DRAWN)

    def test_the_edited_frame_is_not_blended_with_what_was_there(self):
        """The interpolated box at frame 50 is 0.30 across; a blend would land between the two and
        cover neither the detector's subject nor the reviewer's."""
        out, _rep = propagate.edit(self.T, 50, self.DRAWN)
        self.assertNotEqual(shown(out, 50), shown(self.T, 50))
        self.assertEqual(shown(out, 50), self.DRAWN)

    def test_the_written_keyframe_is_manual_and_is_an_anchor(self):
        """Manual so a re-derivation cannot undo it; anchor so a later propagation stops at it."""
        out, _rep = propagate.edit(self.T, 50, self.DRAWN)
        self.assertTrue(kf(out, 50)["manual"])
        self.assertTrue(propagate.is_anchor(kf(out, 50)))

    def test_editing_an_existing_keyframe_replaces_it(self):
        """Two keyframes on one frame would make the rendered box depend on list order."""
        out, _rep = propagate.edit(self.T, 100, self.DRAWN)
        self.assertEqual(len([k for k in out["keyframes"] if k["frame"] == 100]), 1)
        self.assertEqual(stored(out, 100), self.DRAWN)

    def test_keyframes_stay_in_ascending_frame_order(self):
        """densify and masks.carry_over both walk the list assuming it ascends."""
        out, _rep = propagate.edit(self.T, 50, self.DRAWN)
        frames = [int(k["frame"]) for k in out["keyframes"]]
        self.assertEqual(frames, sorted(frames))

    def test_a_box_outside_the_picture_is_clamped(self):
        """A negative origin is silently treated as 0 by drawbox, which shifts the mask instead of
        reporting anything."""
        out, rep = propagate.edit(self.T, 50, (-0.30, 0.90, 0.50, 0.50))
        x, y, w, h = stored(out, 50)
        self.assertGreaterEqual(x, 0.0)
        self.assertLessEqual(round(x + w, 5), 1.0)
        self.assertLessEqual(round(y + h, 5), 1.0)
        self.assertTrue(rep["settled"])

    def test_a_degenerate_box_is_grown_to_the_minimum(self):
        """A zero-size box masks nothing at all, which looks identical to a mask that was never
        applied."""
        out, _rep = propagate.edit(self.T, 50, (0.50, 0.50, 0.0, 0.0))
        _x, _y, w, h = stored(out, 50)
        self.assertGreaterEqual(w, tracks.MIN_BOX)
        self.assertGreaterEqual(h, tracks.MIN_BOX)

    def test_a_box_dragged_off_the_picture_becomes_a_minimum_box_not_nothing(self):
        """Nothing is the one outcome that removes the mask the reviewer was placing, without
        saying so."""
        out, _rep = propagate.edit(self.T, 50, (1.80, 1.80, 0.30, 0.30))
        _x, _y, w, h = stored(out, 50)
        self.assertGreaterEqual(w, tracks.MIN_BOX)
        self.assertGreaterEqual(h, tracks.MIN_BOX)

    def test_an_unknown_mode_writes_nothing(self):
        out, rep = propagate.edit(self.T, 50, self.DRAWN, mode="nudge")
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["wrote"], 0)
        self.assertEqual(out["keyframes"], self.T["keyframes"])

    def test_the_input_track_is_not_touched(self):
        """The caller holds the segment map's own dict; editing in place would change the stored
        track before anything decided the edit was legal."""
        before = [dict(k) for k in self.T["keyframes"]]
        propagate.edit(self.T, 50, self.DRAWN)
        self.assertEqual(self.T["keyframes"], before)
        self.assertEqual(len(self.T["keyframes"]), 2)

    def test_translate_reports_a_resize_because_the_new_size_stops_at_this_frame(self):
        """In translate mode only the centre delta travels, so a reviewer who also resized needs to
        be told that the rest of the shot keeps its own sizes."""
        _out, rep = propagate.edit(self.T, 50, (0.30, 0.30, 0.40, 0.40))
        self.assertTrue(rep["resized"])
        _out, rep = propagate.edit(self.T, 50, (0.50, 0.50, 0.10, 0.10))
        self.assertFalse(rep["resized"])


class OutOfRangeTests(unittest.TestCase):
    """An edit on a frame the track does not cover is a miss being fixed, not a mistake."""

    T = make_track({0: STILL, 100: STILL}, end=101)

    def test_an_edit_past_the_track_range_is_refused_without_shot_bounds(self):
        """One frame past a cut is a black box over the next shot, and the track's span is not
        enough information to rule that out."""
        out, rep = propagate.edit(self.T, 150, (0.5, 0.5, 0.1, 0.1))
        self.assertFalse(rep["ok"])
        self.assertIn("shot", rep["reason"])
        self.assertEqual(rep["wrote"], 0)
        self.assertIsNone(kf(out, 150))

    def test_an_edit_past_the_track_range_is_accepted_inside_the_shot(self):
        """The detector covered part of the shot; the reviewer is extending the mask over the rest
        of it, which is the whole point of shot-level propagation."""
        out, rep = propagate.edit(self.T, 150, (0.5, 0.5, 0.1, 0.1), shot=(0, 200))
        self.assertTrue(rep["ok"])
        self.assertTrue(rep["extended"])
        self.assertEqual(out["end_frame"], 151)
        self.assertEqual(stored(out, 150), (0.5, 0.5, 0.1, 0.1))

    def test_an_edit_outside_the_shot_is_refused(self):
        out, rep = propagate.edit(self.T, 250, (0.5, 0.5, 0.1, 0.1), shot=(0, 200))
        self.assertFalse(rep["ok"])
        self.assertIn("cross a cut", rep["reason"])
        self.assertIsNone(kf(out, 250))

    def test_the_span_never_shrinks(self):
        """A span that got smaller would stop masking frames that were masked, and a mask that
        stops early is a miss."""
        t = make_track({10: STILL, 90: STILL}, start=0, end=200)
        out, _rep = propagate.edit(t, 50, (0.5, 0.5, 0.1, 0.1), shot=(0, 200))
        self.assertEqual((out["start_frame"], out["end_frame"]), (0, 200))


class EscalationTests(unittest.TestCase):
    def test_drawing_a_box_on_a_blackout_clears_the_escalation(self):
        """masks.commands_for checks escalated_to_blackout before it reads a single keyframe, so a
        box drawn on an escalated track would be stored, digested and never rendered."""
        t = make_track({}, start=0, end=100, escalated_to_blackout=True,
                       escalation_reason="track is unstable (mean centre movement 0.120/frame)")
        out, rep = propagate.edit(t, 50, (0.4, 0.4, 0.2, 0.2))
        self.assertTrue(rep["ok"])
        self.assertTrue(rep["cleared_escalation"])
        self.assertFalse(out["escalated_to_blackout"])
        self.assertEqual(stored(out, 50), (0.4, 0.4, 0.2, 0.2))

    def test_the_escalation_it_overrode_is_still_recorded(self):
        """Losing the reason turns a deliberate human override into an unexplained difference
        between two renders of the same film."""
        t = make_track({}, start=0, end=100, escalated_to_blackout=True,
                       escalation_reason="masked area reaches 45% of the picture")
        out, _rep = propagate.edit(t, 50, (0.4, 0.4, 0.2, 0.2))
        self.assertIn("45%", out["escalation_reason"])
        self.assertIn("frame 50", out["escalation_reason"])


class ScopeTests(unittest.TestCase):
    """forward / backward / both, and the ramp a one-sided correction would otherwise drag in."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 100: (0.40, 0.30, 0.10, 0.10)}, end=101)
    DRAWN = (0.30, 0.50, 0.10, 0.10)          # 0.2 below where the track sits at frame 50

    def test_forward_leaves_the_earlier_keyframes_alone(self):
        out, rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD)
        self.assertTrue(rep["ok"])
        self.assertAlmostEqual(kf(out, 0)["y"], 0.30, places=5)
        self.assertFalse(kf(out, 0)["manual"])

    def test_forward_carries_to_the_later_keyframes(self):
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD)
        self.assertAlmostEqual(kf(out, 100)["y"], 0.50, places=5)

    def test_backward_carries_only_to_the_earlier_keyframes(self):
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.BACKWARD)
        self.assertAlmostEqual(kf(out, 0)["y"], 0.50, places=5)
        self.assertAlmostEqual(kf(out, 100)["y"], 0.30, places=5)

    def test_both_carries_in_both_directions(self):
        out, rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.BOTH)
        self.assertEqual(rep["carried"], 2)
        self.assertAlmostEqual(kf(out, 0)["y"], 0.50, places=5)
        self.assertAlmostEqual(kf(out, 100)["y"], 0.50, places=5)

    def test_a_forward_correction_snaps_in_rather_than_gliding_in(self):
        """Without a keyframe holding the old box at frame 49, the renderer would interpolate from
        the frame-0 keyframe to the correction — the mask would slide into place over two seconds,
        which is the swimming motion the whole of tracks.py exists to remove."""
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD)
        self.assertEqual(shown(out, 49), shown(self.T, 49))
        self.assertEqual(shown(out, 50), self.DRAWN)

    def test_the_holder_changes_nothing_before_itself(self):
        """It is planted on the line the renderer was already interpolating along, so it only stops
        the ramp; it does not move anything."""
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD)
        for frame in (0, 10, 25, 48):
            self.assertEqual(shown(out, frame), shown(self.T, frame))

    def test_a_backward_correction_snaps_out_on_the_far_side(self):
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.BACKWARD)
        self.assertEqual(shown(out, 51), shown(self.T, 51))

    def test_an_unknown_scope_writes_nothing_at_all(self):
        """Degrading to a bare edit would put the box on the reviewer's own frame — the part he can
        see — while carrying nothing, so he would never look at the rest of the shot again."""
        out, rep = propagate.propagate(self.T, 50, self.DRAWN, scope="everywhere")
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["wrote"], 0)
        self.assertEqual(out["keyframes"], self.T["keyframes"])


class AnchorTests(unittest.TestCase):
    """Invariant (a): a keyframe a human placed is never overwritten."""

    def anchored(self):
        t = make_track({0: STILL, 25: STILL, 50: STILL}, end=101)
        k = kf(t, 50)
        k["manual"], k["anchor"] = True, True
        k["y"] = 0.70
        return t

    def test_a_manual_edit_is_never_overwritten_by_propagation(self):
        """There is no undo here and no message either. A propagation that reached over an earlier
        correction would erase it, and the reviewer would find out by watching the finished file."""
        t = self.anchored()
        out, _rep = propagate.propagate(t, 0, (0.20, 0.50, 0.10, 0.10),
                                        scope=propagate.FORWARD, shot=(0, 101))
        self.assertEqual(stored(out, 50), stored(t, 50))
        self.assertTrue(kf(out, 50)["anchor"])

    def test_propagation_stops_before_the_anchor_and_says_which_one(self):
        """A reviewer who cannot see that his correction stopped at his own earlier edit will
        assume it covered the shot."""
        t = self.anchored()
        out, rep = propagate.propagate(t, 0, (0.20, 0.50, 0.10, 0.10),
                                       scope=propagate.FORWARD, shot=(0, 101))
        self.assertEqual(rep["window"], (0, 49))
        self.assertIn("frame 50", rep["stopped"]["forward"])
        self.assertAlmostEqual(kf(out, 25)["y"], 0.50, places=5)

    def test_re_editing_the_same_frame_overwrites_your_own_anchor(self):
        """Dragging a frame you already corrected is how a correction gets refined; refusing it
        would make the first drag permanent."""
        t = self.anchored()
        out, rep = propagate.propagate(t, 50, (0.20, 0.10, 0.10, 0.10), scope=propagate.BOTH,
                                       shot=(0, 101))
        self.assertTrue(rep["ok"])
        self.assertTrue(rep["replaced_anchor"])
        self.assertEqual(stored(out, 50), (0.2, 0.1, 0.1, 0.1))

    def test_a_manual_keyframe_with_no_provenance_is_treated_as_an_anchor(self):
        """A hand-drawn box promoted to a keyframe by an older path says `manual` and nothing else.
        The conservative reading is the only safe one when the provenance is unknown."""
        self.assertTrue(propagate.is_anchor({"frame": 5, "x": 0, "y": 0, "w": 1, "h": 1,
                                             "manual": True}))
        self.assertFalse(propagate.is_anchor({"frame": 5, "x": 0, "y": 0, "w": 1, "h": 1,
                                              "manual": False}))

    def test_a_propagated_keyframe_is_not_itself_an_anchor(self):
        """If it were, the first propagation would fossilise the shot and the second correction
        would have nowhere to go — back to one drag per keyframe."""
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        once, _rep = propagate.propagate(t, 0, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        self.assertTrue(kf(once, 50)["manual"])
        self.assertFalse(kf(once, 50)["anchor"])
        twice, rep = propagate.propagate(once, 100, (0.40, 0.10, 0.10, 0.10),
                                         scope=propagate.BACKWARD, shot=(0, 101))
        self.assertTrue(rep["ok"])
        self.assertAlmostEqual(kf(twice, 50)["y"], 0.10, places=5)

    def test_exactly_one_keyframe_is_an_anchor_after_one_edit(self):
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        out, _rep = propagate.propagate(t, 50, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        self.assertEqual([int(k["frame"]) for k in out["keyframes"] if propagate.is_anchor(k)], [50])


class ShotBoundaryTests(unittest.TestCase):
    """Invariant (b): the correction stops at the cut, whatever else it is asked to do."""

    T = make_track({0: STILL, 100: STILL, 200: STILL}, end=201)

    def test_propagation_writes_nothing_past_the_shot_end(self):
        """A box that bleeds one frame past a cut is painted over whatever the next shot is."""
        before = dict(kf(self.T, 200))
        out, rep = propagate.propagate(self.T, 10, (0.20, 0.50, 0.10, 0.10),
                                       scope=propagate.FORWARD, shot=(0, 150))
        self.assertEqual(rep["window"], (10, 149))
        self.assertEqual(kf(out, 200), before)
        self.assertAlmostEqual(kf(out, 100)["y"], 0.50, places=5)

    def test_propagation_writes_nothing_before_the_shot_start(self):
        t = make_track({0: STILL, 100: STILL, 200: STILL}, end=201)
        before = dict(kf(t, 0))
        out, rep = propagate.propagate(t, 150, (0.20, 0.50, 0.10, 0.10),
                                       scope=propagate.BACKWARD, shot=(120, 201))
        self.assertEqual(rep["window"][0], 120)
        self.assertEqual(kf(out, 0), before)

    def test_no_keyframe_ends_up_outside_the_shot(self):
        out, _rep = propagate.propagate(self.T, 10, (0.20, 0.50, 0.10, 0.10),
                                        scope=propagate.BOTH, shot=(0, 150))
        written = [int(k["frame"]) for k in out["keyframes"] if k["manual"]]
        self.assertTrue(all(0 <= f < 150 for f in written), written)

    def test_the_span_never_grows_past_the_shot(self):
        t = make_track({0: STILL, 100: STILL}, end=101)
        out, _rep = propagate.propagate(t, 90, (0.20, 0.50, 0.10, 0.10), shot=(0, 120))
        self.assertLessEqual(out["end_frame"], 120)

    def test_with_no_shot_bounds_the_window_is_the_track_span_and_the_report_says_so(self):
        """The track's span lies inside one shot, so the fallback is narrower and never wider — but
        it cannot reach the frames of the shot the detector never covered, and the caller has to be
        able to tell which window it got."""
        t = make_track({40: STILL, 60: STILL}, start=40, end=61)
        _out, rep = propagate.propagate(t, 50, (0.20, 0.50, 0.10, 0.10))
        self.assertEqual(rep["bounds_from"], "track")
        self.assertEqual(rep["window"], (40, 60))


class DecayTests(unittest.TestCase):
    """The default is a full carry, and the reason is the same asymmetry as everywhere else."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 50: (0.20, 0.30, 0.10, 0.10),
                    100: (0.20, 0.30, 0.10, 0.10)}, end=101)
    DRAWN = (0.20, 0.50, 0.10, 0.10)

    def test_by_default_the_correction_reaches_the_far_end_undiminished(self):
        """Fading it out returns the mask to the position the reviewer has just demonstrated is
        wrong, at the end of the shot where nobody is looking."""
        out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                       shot=(0, 101))
        self.assertIsNone(rep["decay_frames"])
        self.assertAlmostEqual(kf(out, 50)["y"], 0.50, places=5)
        self.assertAlmostEqual(kf(out, 100)["y"], 0.50, places=5)

    def test_decay_fades_the_correction_with_distance(self):
        """For the narrower real case: a track that is right except through one occlusion."""
        out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                       shot=(0, 101), decay=True, decay_frames=100)
        self.assertEqual(rep["decay_frames"], 100)
        self.assertAlmostEqual(kf(out, 50)["y"], 0.40, places=5)

    def test_a_keyframe_the_decay_cannot_reach_is_left_unmarked(self):
        """A keyframe this module did not change must not claim to be a human edit, or a later
        re-derivation is blocked from improving it for nothing."""
        out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                       shot=(0, 101), decay=True, decay_frames=100)
        self.assertFalse(kf(out, 100)["manual"])
        self.assertAlmostEqual(kf(out, 100)["y"], 0.30, places=5)
        self.assertEqual(rep["carried"], 1)

    def test_the_weight_is_one_at_the_edited_frame_and_zero_at_the_limit(self):
        self.assertEqual(propagate.blend_weight(0, 48), 1.0)
        self.assertEqual(propagate.blend_weight(48, 48), 0.0)
        self.assertEqual(propagate.blend_weight(200, 48), 0.0)
        self.assertAlmostEqual(propagate.blend_weight(24, 48), 0.5, places=6)

    def test_no_decay_limit_means_no_decay(self):
        self.assertEqual(propagate.blend_weight(9999, None), 1.0)
        self.assertEqual(propagate.blend_weight(9999, 0), 1.0)

    def test_the_decay_is_symmetric_around_the_edited_frame(self):
        self.assertEqual(propagate.blend_weight(-24, 48), propagate.blend_weight(24, 48))


class ModeTests(unittest.TestCase):
    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 50: (0.25, 0.30, 0.20, 0.20),
                    100: (0.30, 0.30, 0.10, 0.10)}, end=101)
    DRAWN = (0.60, 0.60, 0.15, 0.15)

    def test_translate_keeps_each_keyframes_own_size(self):
        """The detector's boxes differ in size within a shot because the subject's apparent size
        does; a reposition should not flatten that into one rectangle."""
        out, _rep = propagate.propagate(self.T, 0, self.DRAWN, mode=propagate.TRANSLATE,
                                        scope=propagate.FORWARD, shot=(0, 101))
        self.assertAlmostEqual(kf(out, 50)["w"], 0.20, places=5)
        self.assertAlmostEqual(kf(out, 100)["w"], 0.10, places=5)

    def test_translate_moves_every_keyframe_by_the_same_centre_delta(self):
        out, _rep = propagate.propagate(self.T, 0, self.DRAWN, mode=propagate.TRANSLATE,
                                        scope=propagate.FORWARD, shot=(0, 101))
        # centre moved from (0.25, 0.35) to (0.675, 0.675): +0.425, +0.325.
        self.assertAlmostEqual(kf(out, 50)["x"], 0.675, places=5)
        self.assertAlmostEqual(kf(out, 50)["y"], 0.625, places=5)

    def test_replace_writes_the_new_box_verbatim_down_the_window(self):
        """Correct when the detector's motion was the fault — a swimming or jittering track — and
        wrong when the subject genuinely moves, which is why translate is the default."""
        out, _rep = propagate.propagate(self.T, 0, self.DRAWN, mode=propagate.REPLACE,
                                        scope=propagate.FORWARD, shot=(0, 101))
        self.assertEqual(stored(out, 50), self.DRAWN)
        self.assertEqual(stored(out, 100), self.DRAWN)

    def test_both_modes_put_exactly_the_drawn_box_on_the_edited_frame(self):
        for mode in propagate.MODES:
            out, _rep = propagate.propagate(self.T, 50, self.DRAWN, mode=mode, shot=(0, 101))
            self.assertEqual(stored(out, 50), self.DRAWN, mode)


class ManualMarkingTests(unittest.TestCase):
    """Re-deriving a track from cached detections is free and routine; the human edit is the one
    thing in it that cannot be re-derived."""

    T = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)

    def test_every_keyframe_this_module_writes_says_manual(self):
        """pass2.build_tracks keeps a track that has a manual keyframe and rebuilds one that does
        not, so an unmarked keyframe is one a threshold change silently discards."""
        out, _rep = propagate.propagate(self.T, 50, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        changed = [k for k in out["keyframes"] if (k["x"], k["y"]) != (STILL[0], STILL[1])]
        self.assertTrue(changed)
        self.assertTrue(all(k["manual"] for k in changed))

    def test_the_holder_keyframe_is_manual_too(self):
        out, _rep = propagate.propagate(self.T, 50, (0.20, 0.50, 0.10, 0.10),
                                        scope=propagate.FORWARD, shot=(0, 101))
        self.assertIsNotNone(kf(out, 49))
        self.assertTrue(kf(out, 49)["manual"])
        self.assertFalse(kf(out, 49)["anchor"])

    def test_written_keyframes_carry_the_fields_the_renderer_reads(self):
        out, _rep = propagate.propagate(self.T, 50, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        for k in out["keyframes"]:
            for field in ("frame", "x", "y", "w", "h", "interpolated", "manual"):
                self.assertIn(field, k)

    def test_coordinates_are_stored_at_the_same_precision_as_derived_ones(self):
        """pass2.decisions_digest hashes manual keyframes as strings; an unrounded float would make
        the digest depend on the order the arithmetic happened in, and a moved digest throws away
        every finished segment."""
        out, _rep = propagate.propagate(self.T, 50, (0.123456789, 0.5, 0.1, 0.1), shot=(0, 101))
        for k in out["keyframes"]:
            for field in ("x", "y", "w", "h"):
                self.assertEqual(k[field], round(k[field], propagate.PLACES))


class DegenerateTrackTests(unittest.TestCase):
    def test_a_single_keyframe_track_takes_an_edit_and_carries_nothing(self):
        t = make_track({0: STILL}, end=100)
        out, rep = propagate.propagate(t, 0, (0.20, 0.50, 0.10, 0.10), shot=(0, 100))
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["carried"], 0)
        self.assertEqual(stored(out, 0), (0.2, 0.5, 0.1, 0.1))

    def test_a_single_keyframe_track_edited_elsewhere_gains_a_second(self):
        """One keyframe is the whole track, so the default two-sided carry has exactly one other
        keyframe to reach — and reaching it is the point: the box was wrong at frame 0 too."""
        t = make_track({0: STILL}, end=100)
        out, rep = propagate.propagate(t, 60, (0.20, 0.50, 0.10, 0.10), shot=(0, 100))
        self.assertTrue(rep["ok"])
        self.assertEqual(len(out["keyframes"]), 2)
        self.assertEqual(rep["carried"], 1)
        self.assertEqual(shown(out, 0), (0.2, 0.5, 0.1, 0.1))

    def test_a_track_with_no_keyframes_says_there_was_nothing_to_carry_to(self):
        """Stating it plainly beats reporting a successful propagation that moved nothing."""
        t = make_track({}, start=0, end=100)
        out, rep = propagate.propagate(t, 50, (0.40, 0.40, 0.20, 0.20), shot=(0, 100))
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["carried"], 0)
        self.assertIn("nothing to carry", rep["reason"])
        self.assertEqual(len(out["keyframes"]), 1)

    def test_an_empty_span_is_refused_rather_than_written_to(self):
        t = make_track({}, start=50, end=50)
        _out, rep = propagate.edit(t, 50, (0.4, 0.4, 0.2, 0.2))
        self.assertFalse(rep["ok"])


class SettleBoxTests(unittest.TestCase):
    def test_the_minimum_size_survives_at_the_picture_edge(self):
        """tracks.enforce_min grows about the centre and then clamps, so a box centred on the edge
        comes back under the minimum — the clamp undoes the growth. Insetting the centre first is
        what stops a mask at the frame edge from being a speck."""
        _x, _y, w, h = propagate.settle_box((0.0, 0.0, 0.0, 0.0))
        self.assertAlmostEqual(w, tracks.MIN_BOX, places=6)
        self.assertAlmostEqual(h, tracks.MIN_BOX, places=6)

    def test_a_valid_box_passes_through_unchanged(self):
        box = (0.25, 0.35, 0.20, 0.30)
        got = tuple(round(v, 5) for v in propagate.settle_box(box))
        self.assertEqual(got, box)

    def test_the_result_is_always_inside_the_unit_square(self):
        for box in ((-0.5, -0.5, 0.3, 0.3), (0.9, 0.9, 0.5, 0.5), (1.5, 1.5, 0.5, 0.5),
                    (0.4, 0.4, -0.2, -0.2)):
            x, y, w, h = propagate.settle_box(box)
            self.assertGreaterEqual(round(x, 6), 0.0, box)
            self.assertGreaterEqual(round(y, 6), 0.0, box)
            self.assertLessEqual(round(x + w, 6), 1.0, box)
            self.assertLessEqual(round(y + h, 6), 1.0, box)


if __name__ == "__main__":
    unittest.main()
