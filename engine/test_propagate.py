"""Tests for propagate.py — one drag carried across a shot, without destroying an earlier one.

Two behaviours in here are worth more than the rest put together, because neither of them fails
loudly: propagation writing through a keyframe a human placed, and propagation reaching one frame
past a cut. There is no undo in this pipeline and no message either, so a regression in either is
found by watching the finished film.

A third joined them on 2026-09-23, and it is the reason `painted_px` below exists: the module used
to measure every correction against an INTERPOLATED box while the render HOLDS each keyframe until
the next sendcmd, and two of its own tests asserted the interpolation. A test that checks the editor
against the editor's own model of the renderer cannot catch that, so the tests that matter here
replay the sendcmd script masks.py actually writes and read the geometry out of it."""

import unittest

import masks
import propagate
import timing
import tracks


STILL = (0.20, 0.30, 0.10, 0.10)

ACTIVE = (1920, 1080, 0, 0)               # a 1080p picture with no letterbox bars
RATE = "24000/1001"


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


def painted_px(track, frame, active=ACTIVE, rate=RATE):
    """(x, y, w, h) integer pixels drawbox is HOLDING at `frame`, or None if nothing is painted.

    Read back out of the command list masks.commands_for writes, which is the only witness the
    editor's own arithmetic cannot fool. masks emits one ABSOLUTE geometry command per keyframe
    (drawbox rejects `n` in expressions, so nothing tweens in-filter) at that keyframe's midpoint
    timestamp, and sendcmd applies a command at the first frame whose pts reaches it — so the box
    steps at each keyframe and holds until the next one."""
    pts = float(frame) / float(timing.parse_rate(rate))
    geom = None
    for seconds, command in masks.commands_for([(0, track)], active, rate, 0):
        if seconds > pts + 1e-9:          # the timestamps are frame midpoints: half a frame of slack
            break
        vals = {}
        for part in command.split(","):
            bits = part.split()
            vals[bits[1]] = bits[2]
        geom = None if vals.get("color") == "black@0" else \
            (int(vals["x"]), int(vals["y"]), int(vals["w"]), int(vals["h"]))
    return geom


def drag_px(track, frame, dx, dy):
    """The box a reviewer produces by dragging the box he SEES at `frame` by (dx, dy) pixels."""
    x, y, w, h = painted_px(track, frame)
    return ((x + dx) / float(ACTIVE[0]), (y + dy) / float(ACTIVE[1]),
            w / float(ACTIVE[0]), h / float(ACTIVE[1]))


def drifting_track(shot=(0, 120)):
    """The track defect 1 was measured on: a subject drifting right, keyframes every few frames to
    frame 40, then one manual keyframe at frame 100 — so the render holds x=666 px from frame 40 to
    frame 99 and there is a 2.5-second gap with no command in it at all."""
    tr = tracks.build_track({"id": "m1", "label": "torso", "start_frame": 0, "end_frame": 41},
                            [(f, [(0.30 + 0.0025 * f, 0.35, 0.10, 0.18)])
                             for f in range(0, 41, 4)], RATE, 4)
    out, _rep = propagate.edit(tr, 100, (0.70, 0.35, 0.10, 0.18), shot=shot)
    return out


def legacy_propagated_track(drag=70, count=10, step=10):
    """The track the build with the double-apply defect left behind after ONE propagation from
    `drag`: every keyframe `manual: True` with NO `origin`, `anchor: True` on the frame the reviewer
    dragged and `anchor: False` on the ones the carry reached.

    This is the shape of every segment map on this machine — there is no migration step — so it is
    the shape the re-drag loop has to work in, not a hypothetical one."""
    t = make_track({f: STILL for f in range(0, count * step, step)}, start=0, end=count * step)
    for k in t["keyframes"]:
        k["manual"] = True
        k["anchor"] = int(k["frame"]) == int(drag)
    return t


class BoxAtTests(unittest.TestCase):
    """What the track shows. Every correction is measured against this, so an approximation here
    would put a small invisible error into every edit."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 100: (0.40, 0.30, 0.10, 0.10)}, end=101)

    def test_a_frame_that_is_a_keyframe_returns_that_box_exactly(self):
        """If box_at only approximated a keyframe, a translate delta computed at that frame would
        carry that approximation to every other keyframe in the shot."""
        self.assertEqual(shown(self.T, 0), (0.2, 0.3, 0.1, 0.1))
        self.assertEqual(shown(self.T, 100), (0.4, 0.3, 0.1, 0.1))

    def test_a_frame_between_two_keyframes_holds_the_earlier_keyframe(self):
        """This test used to assert the interpolated 0.30 with the rationale "the renderer
        interpolates". It does not: masks emits one absolute sendcmd per keyframe and drawbox rejects
        `n`, so 0.20 is what is on screen at frame 50 — and what the reviewer drags."""
        self.assertEqual(shown(self.T, 50), (0.2, 0.3, 0.1, 0.1))
        self.assertEqual(shown(self.T, 99), (0.2, 0.3, 0.1, 0.1))
        self.assertEqual(masks.to_pixels(shown(self.T, 50), ACTIVE), painted_px(self.T, 50))

    def test_it_clamps_outside_the_range_rather_than_reporting_nothing(self):
        """The render holds the last box and paints nothing before the first; an editor that returned
        None here would refuse to measure the correction on the frame a reviewer is most likely to
        draw on — the one where the mask is missing."""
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
        """The box being held at frame 50 is 0.20 across; a blend would land between the two and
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

    def test_a_forward_correction_snaps_in_because_the_render_holds(self):
        """The mask must not slide into place over the preceding seconds — that swimming motion is
        what the whole of tracks.py exists to remove. Under the hold it snaps in for free: frame 49
        is still commanded by the frame-0 keyframe, which forward scope never touches."""
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD)
        self.assertEqual(shown(out, 49), shown(self.T, 49))
        self.assertEqual(shown(out, 50), self.DRAWN)

    def test_a_forward_correction_moves_nothing_before_itself(self):
        """The keyframe that used to be planted at 49 to "stop the ramp" held an interpolated box and
        moved the frame it landed on. See OneSidedScopeTests for the measured pixels."""
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD)
        for frame in (0, 10, 25, 48, 49):
            self.assertEqual(shown(out, frame), shown(self.T, frame))

    def test_a_backward_correction_snaps_out_on_the_far_side(self):
        """The holder at frame 51 is what makes this true: the drawn box is otherwise held from 50
        all the way to the next keyframe."""
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.BACKWARD)
        self.assertEqual(shown(out, 51), shown(self.T, 51))
        self.assertEqual(shown(out, 99), shown(self.T, 99))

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

    def test_a_propagated_keyframe_is_an_anchor_to_every_other_frames_correction(self):
        """It used to be written `manual: True, anchor: False`, and a keyframe that is unrecoverable
        human work to pass2 while being fair game to the next propagation is what let a second
        correction add its delta on top of the first one's. See SecondCorrectionTests."""
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        once, _rep = propagate.propagate(t, 0, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        self.assertTrue(kf(once, 50)["manual"])
        self.assertTrue(propagate.is_anchor(kf(once, 50)))
        self.assertEqual(propagate.origin_of(kf(once, 50)), 0)

    def test_the_keyframes_one_drag_produced_all_record_the_frame_that_was_dragged(self):
        """`origin` is what keeps the shot from fossilising: it is how a re-drag of frame 50 tells
        its own derived keyframes apart from somebody else's earlier correction."""
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        out, _rep = propagate.propagate(t, 50, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        self.assertTrue(all(propagate.is_anchor(k) for k in out["keyframes"]))
        self.assertEqual(sorted(propagate.origin_of(k) for k in out["keyframes"]), [50, 50, 50])
        self.assertFalse(any(propagate.blocks_correction(k, 50) for k in out["keyframes"]))
        self.assertTrue(all(propagate.blocks_correction(k, 70) for k in out["keyframes"]))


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
        """None is the only way to say it. This used to assert that 0 said it too, which is the bug
        DecayBoundaryTests covers: the same number was also the report's way of saying "faded out
        immediately"."""
        self.assertEqual(propagate.blend_weight(9999, None), 1.0)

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
        """It has to survive a re-derivation for the same reason the correction does: without it the
        drawn box would be held forward over frames a backward-only edit did not ask to change."""
        out, _rep = propagate.propagate(self.T, 50, (0.20, 0.50, 0.10, 0.10),
                                        scope=propagate.BACKWARD, shot=(0, 101))
        self.assertIsNotNone(kf(out, 51))
        self.assertTrue(kf(out, 51)["manual"])

    def test_the_holder_claims_no_correction_of_its_own(self):
        """It re-states the detector's box, so a later drag must be free to move it; marking it an
        anchor would leave a one-keyframe island of old geometry in the middle of a later
        correction, which is the slide-away-and-back this module exists to prevent."""
        out, _rep = propagate.propagate(self.T, 50, (0.20, 0.50, 0.10, 0.10),
                                        scope=propagate.BACKWARD, shot=(0, 101))
        self.assertFalse(propagate.is_anchor(kf(out, 51)))
        self.assertFalse(propagate.blocks_correction(kf(out, 51), 80))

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


class RenderAgreementTests(unittest.TestCase):
    """The premise of every delta in this module is that box_at returns the box on screen. These
    tests check it against the sendcmd script rather than against the editor's own model."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 100: (0.40, 0.30, 0.10, 0.10)}, end=101)

    def test_box_at_returns_the_geometry_the_sendcmd_script_holds_on_that_frame(self):
        """Caught 2026-09-23: box_at interpolated. On this fixture masks emits exactly two geometry
        commands, at frames 0 and 100, so drawbox holds x=384 px across frames 0-99 — while box_at
        claimed 576 px at frame 50. Every delta carried that 192 px of invisible error."""
        for frame in (0, 1, 25, 50, 99, 100):
            got = masks.to_pixels(propagate.box_at(self.T["keyframes"], frame), ACTIVE)
            self.assertEqual(got, painted_px(self.T, frame), frame)

    def test_box_at_agrees_with_the_script_on_a_track_the_detector_built(self):
        """The disagreement was bounded by tracks.KEYFRAME_TOLERANCE only until the first edit; on
        the measured track it peaked at 0.004 normalised even before one."""
        tr = drifting_track()
        for frame in range(0, 101, 7):
            got = masks.to_pixels(propagate.box_at(tr["keyframes"], frame), ACTIVE)
            self.assertEqual(got, painted_px(tr, frame), frame)

    def test_a_correction_between_keyframes_carries_the_way_it_was_dragged(self):
        """Defect measured 2026-09-23: dragging the painted box at frame 70 right by 200 px on this
        track carried -139 px instead, because the delta was taken against an interpolated 1005 px
        rather than the 666 px on screen. The mask moved 106 px AWAY from the subject across the
        first 1.7 s of the shot, with report['ok'] True and nothing in the report saying so."""
        tr = drifting_track()
        was = dict((f, painted_px(tr, f)) for f in (0, 20, 40, 70))
        out, rep = propagate.propagate(tr, 70, drag_px(tr, 70, 200, 0), shot=(0, 120))
        self.assertTrue(rep["ok"])
        for frame, before in was.items():
            self.assertAlmostEqual(painted_px(out, frame)[0], before[0] + 200, delta=2, msg=frame)

    def test_the_earlier_manual_keyframe_still_ends_the_window(self):
        """The same drag must not reach the frame-100 edit, whatever the delta turns out to be."""
        tr = drifting_track()
        before = painted_px(tr, 100)
        out, rep = propagate.propagate(tr, 70, drag_px(tr, 70, 200, 0), shot=(0, 120))
        self.assertEqual(rep["window"], (0, 99))
        self.assertEqual(painted_px(out, 100), before)


class OneSidedScopeTests(unittest.TestCase):
    """What a forward-only or backward-only correction is allowed to change on screen."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 100: (0.40, 0.30, 0.10, 0.10)}, end=101)
    DRAWN = (0.30, 0.50, 0.10, 0.10)

    def test_a_forward_correction_changes_no_painted_frame_before_itself(self):
        """Defect measured 2026-09-23: the 'holder' keyframe planted at lo-1 held the INTERPOLATED
        box, so on the drifting track the frame-69 box jumped from 666 px to 994 px — on a frame the
        report said nothing had happened to: carried 0, 'backward stops at scope is forward only'."""
        tr = drifting_track()
        was = dict((f, painted_px(tr, f)) for f in (0, 20, 40, 60, 69))
        out, rep = propagate.propagate(tr, 70, drag_px(tr, 70, 200, 0),
                                       scope=propagate.FORWARD, shot=(0, 120))
        self.assertEqual(rep["carried"], 0)
        for frame, before in was.items():
            self.assertEqual(painted_px(out, frame), before, frame)

    def test_a_forward_correction_plants_no_keyframe_before_the_edited_frame(self):
        """There is no ramp to stop: the render holds the previous keyframe until the edited frame,
        so the correction already snaps in. A keyframe planted to stop it costs a sendcmd line and
        moves the box on the one frame it lands on."""
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.FORWARD,
                                        shot=(0, 101))
        self.assertIsNone(kf(out, 49))
        self.assertEqual([int(k["frame"]) for k in out["keyframes"]], [0, 50, 100])

    def test_a_backward_correction_leaves_every_later_frame_painted_as_it_was(self):
        """This is what the holder is FOR under the hold, and it is not decoration: without a
        keyframe restoring the old box at frame+1 the drawn box is held all the way to the next
        keyframe, so a backward-only correction would rewrite the whole gap after it."""
        was = dict((f, painted_px(self.T, f)) for f in (51, 60, 99, 100))
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.BACKWARD,
                                        shot=(0, 101))
        for frame, before in was.items():
            self.assertEqual(painted_px(out, frame), before, frame)

    def test_the_holder_restores_the_box_that_was_painted_there_not_an_interpolation_of_it(self):
        out, _rep = propagate.propagate(self.T, 50, self.DRAWN, scope=propagate.BACKWARD,
                                        shot=(0, 101))
        holder = kf(out, 51)
        self.assertIsNotNone(holder)
        self.assertEqual((holder["x"], holder["y"], holder["w"], holder["h"]),
                         (0.20, 0.30, 0.10, 0.10))
        self.assertTrue(holder["manual"])


class SecondCorrectionTests(unittest.TestCase):
    """A correction made after an earlier one. The two baselines are the whole difficulty."""

    def first_edit(self):
        """Keyframes at 0/11/50/99, frame 0 an earlier correction, then one propagation from frame
        99 that moves 11, 50 and 99 down to y=0.665."""
        t = make_track({0: (0.40, 0.365, 0.17, 0.17), 11: (0.40, 0.365, 0.17, 0.17),
                        50: (0.40, 0.365, 0.17, 0.17), 99: (0.40, 0.365, 0.17, 0.17)}, end=100)
        k = kf(t, 0)
        k["manual"], k["anchor"] = True, True
        once, rep = propagate.propagate(t, 99, (0.40, 0.665, 0.17, 0.17), shot=(0, 100))
        self.assertEqual(rep["carried"], 2)
        return once

    def test_a_later_correction_does_not_re_apply_the_earlier_ones_delta(self):
        """Defect measured 2026-09-23: the frame-5 drag added its delta on top of the delta already
        baked into keyframes 11 and 50, taking them to y=0.82864 — +262 px on a box 272 px tall, so
        the subject was uncovered for 88 of the shot's 100 frames and the box then snapped back at
        frame 99. report['reason'] said only 'carried the frame 5 correction to 2 keyframe(s)'."""
        once = self.first_edit()
        twice, rep = propagate.propagate(once, 5, (0.40, 0.665, 0.17, 0.17), shot=(0, 100))
        self.assertAlmostEqual(kf(twice, 11)["y"], 0.665, places=5)
        self.assertAlmostEqual(kf(twice, 50)["y"], 0.665, places=5)
        self.assertAlmostEqual(kf(twice, 99)["y"], 0.665, places=5)
        self.assertEqual(rep["carried"], 0)

    def test_a_later_correction_says_which_earlier_keyframe_ended_it(self):
        """Carrying nothing is only honest if the reviewer is told why, or he will assume the shot
        is fixed and never look at it again."""
        once = self.first_edit()
        _twice, rep = propagate.propagate(once, 5, (0.40, 0.665, 0.17, 0.17), shot=(0, 100))
        self.assertEqual(rep["window"], (1, 10))
        self.assertIn("frame 11", rep["stopped"]["forward"])
        self.assertIn("frame 0", rep["stopped"]["backward"])

    def test_re_dragging_the_same_frame_still_carries_across_the_whole_shot(self):
        """The other half of the invariant, and the reason derived keyframes cannot be barriers to
        everything: refining the drag you just made is the normal loop — drag, watch it, drag again —
        and if his own propagation fossilised the shot he would be back to one drag per keyframe,
        with 18 of them on the measured track and no undo anywhere."""
        tr = drifting_track()
        once, rep1 = propagate.propagate(tr, 70, drag_px(tr, 70, 200, 0), shot=(0, 120))
        self.assertEqual(rep1["carried"], 18)
        twice, rep2 = propagate.propagate(once, 70, drag_px(once, 70, -50, 0), shot=(0, 120))
        self.assertEqual(rep2["carried"], 18)
        for frame in (0, 20, 40, 70):
            self.assertAlmostEqual(painted_px(twice, frame)[0],
                                   painted_px(once, frame)[0] - 50, delta=2, msg=frame)

    def test_a_derived_keyframe_from_the_build_with_the_defect_is_read_as_an_anchor(self):
        """`manual: True, anchor: False` with no `origin` is the shape the old build wrote on every
        derived correction, and the segment maps already on disk are full of them. There is no
        migration step, so reading them as overwritable would leave the double-apply in place on
        exactly the state that cannot be re-derived."""
        legacy = {"frame": 50, "x": 0.20, "y": 0.50, "w": 0.10, "h": 0.10,
                  "interpolated": False, "manual": True, "anchor": False}
        self.assertTrue(propagate.is_anchor(legacy))
        self.assertTrue(propagate.blocks_correction(legacy, 10))

    def test_a_correction_stops_at_a_derived_keyframe_an_older_build_left_behind(self):
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        k = kf(t, 50)
        k["manual"], k["anchor"], k["y"] = True, False, 0.50
        out, rep = propagate.propagate(t, 0, (0.20, 0.10, 0.10, 0.10),
                                       scope=propagate.FORWARD, shot=(0, 101))
        self.assertEqual(rep["window"], (0, 49))
        self.assertIn("frame 50", rep["stopped"]["forward"])
        self.assertAlmostEqual(kf(out, 50)["y"], 0.50, places=5)

    def test_a_keyframe_propagation_wrote_is_not_overwritten_from_another_frame(self):
        """It says `manual`: pass2.build_tracks will not rebuild the track because of it and
        decisions_digest hashes it as Adam's edit. A keyframe that is unrecoverable human work for
        one part of the pipeline and fair game for the next propagation is not a coherent state."""
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        once, _rep = propagate.propagate(t, 0, (0.20, 0.50, 0.10, 0.10), shot=(0, 101))
        self.assertTrue(kf(once, 50)["manual"])
        twice, rep = propagate.propagate(once, 100, (0.40, 0.10, 0.10, 0.10),
                                         scope=propagate.BACKWARD, shot=(0, 101))
        self.assertTrue(rep["ok"])
        self.assertEqual(stored(twice, 50), stored(once, 50))
        self.assertIn("frame 50", rep["stopped"]["backward"])


class BackwardAnchorTests(unittest.TestCase):
    """The mirror image of AnchorTests, which tested the forward direction only.

    Both guards on the backward side — window_for's clamp and the carry loop's second check — could
    be removed together with all 62 tests still green, while propagation silently erased the
    reviewer's earlier correction BEHIND the edited frame."""

    def anchored_behind(self):
        t = make_track({0: STILL, 50: STILL, 100: STILL}, end=101)
        k = kf(t, 0)
        k["manual"], k["anchor"], k["y"] = True, True, 0.70
        return t

    def test_a_backward_propagation_never_writes_through_an_earlier_edit_behind_it(self):
        t = self.anchored_behind()
        out, _rep = propagate.propagate(t, 100, (0.20, 0.10, 0.10, 0.10),
                                        scope=propagate.BACKWARD, shot=(0, 101))
        self.assertEqual(stored(out, 0), stored(t, 0))
        self.assertTrue(kf(out, 0)["anchor"])

    def test_the_backward_window_starts_after_the_earlier_edit_and_names_it(self):
        t = self.anchored_behind()
        _out, rep = propagate.propagate(t, 100, (0.20, 0.10, 0.10, 0.10),
                                        scope=propagate.BACKWARD, shot=(0, 101))
        self.assertEqual(rep["window"], (1, 100))
        self.assertIn("frame 0", rep["stopped"]["backward"])

    def test_a_two_sided_propagation_is_clamped_on_both_sides_at_once(self):
        t = self.anchored_behind()
        k = kf(t, 100)
        k["manual"], k["anchor"] = True, True
        out, rep = propagate.propagate(t, 50, (0.20, 0.10, 0.10, 0.10), shot=(0, 101))
        self.assertEqual(rep["window"], (1, 99))
        self.assertEqual(stored(out, 0), stored(t, 0))
        self.assertEqual(stored(out, 100), stored(t, 100))


class DecayBoundaryTests(unittest.TestCase):
    """decay_frames at and around zero, where the parameter used to invert."""

    T = make_track({0: (0.20, 0.30, 0.10, 0.10), 50: (0.20, 0.30, 0.10, 0.10),
                    100: (0.20, 0.30, 0.10, 0.10)}, end=101)
    DRAWN = (0.20, 0.50, 0.10, 0.10)

    def test_a_zero_frame_decay_reaches_nothing_instead_of_everything(self):
        """Caught 2026-09-23: decay_frames=0 carried at FULL strength to the far end of the shot —
        y=0.50 at frames 50 AND 100 — while the report said decay_frames 0, so a UI would have told
        the reviewer the correction faded to nothing on every keyframe it had in fact fully moved
        and marked manual. decay_frames=1 carried nothing, so the parameter inverted at 0."""
        out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                       shot=(0, 101), decay=True, decay_frames=0)
        self.assertEqual(rep["carried"], 0)
        self.assertEqual(rep["decay_frames"], 0)
        self.assertAlmostEqual(kf(out, 50)["y"], 0.30, places=5)
        self.assertAlmostEqual(kf(out, 100)["y"], 0.30, places=5)
        self.assertFalse(kf(out, 50)["manual"])

    def test_the_reach_never_grows_as_the_number_shrinks(self):
        """The whole point of a single number the reviewer sets is that he can predict it."""
        reached = []
        for n in (0, 1, 40, 60, 200):
            _out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                            shot=(0, 101), decay=True, decay_frames=n)
            reached.append(rep["carried"])
        self.assertEqual(reached, sorted(reached), reached)

    def test_zero_and_no_decay_at_all_are_no_longer_the_same_answer(self):
        self.assertEqual(propagate.blend_weight(9999, None), 1.0)
        self.assertEqual(propagate.blend_weight(9999, 0), 0.0)
        self.assertEqual(propagate.blend_weight(1, 0), 0.0)

    def test_a_fractional_reach_is_used_as_given_rather_than_truncated(self):
        """int() truncation made 0.5 behave as 0 — which used to mean a full carry — and 1.5 as 1."""
        self.assertAlmostEqual(propagate.blend_weight(1, 1.5), 1.0 - 1.0 / 1.5, places=6)
        self.assertEqual(propagate.blend_weight(1, 0.5), 0.0)

    def test_decay_switched_on_with_no_reach_number_is_refused_before_anything_is_written(self):
        """It used to raise TypeError from int(None) halfway through, after the edit was written."""
        out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                       shot=(0, 101), decay=True, decay_frames=None)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["wrote"], 0)
        self.assertIn("decay", rep["reason"])
        self.assertEqual(out["keyframes"], self.T["keyframes"])

    def test_a_reach_that_is_not_a_distance_is_refused_rather_than_written(self):
        """A negative reach would mirror the ramp; NaN passes every comparison in the ramp and writes
        NaN coordinates into the segment map, where nothing catches them before the render."""
        for bad in (-10, float("nan"), "soon"):
            out, rep = propagate.propagate(self.T, 0, self.DRAWN, scope=propagate.FORWARD,
                                           shot=(0, 101), decay=True, decay_frames=bad)
            self.assertFalse(rep["ok"], bad)
            self.assertIn("decay", rep["reason"])
            self.assertEqual(out["keyframes"], self.T["keyframes"])


class LegacyTrackTests(unittest.TestCase):
    """Tracks written before `origin` existed, which is all of them.

    REGRESSION 2026-09-23. The exemption that keeps the drag-watch-drag loop alive was keyed on
    `origin`, and nothing on disk has one: `is_anchor` read `manual: True, anchor: False` with no
    origin as an anchor and `origin_of` fell back to the keyframe's own frame, so on a 10-keyframe
    track carrying one old propagation from frame 70, re-dragging frame 70 — the exempt case, the
    whole point of the exemption — carried 0 keyframes inside a window of (61, 79). Every old derived
    keyframe blocked every correction, including the one made at the frame that produced it, which is
    one drag per keyframe in a pipeline with no undo. The release note called it "one unnecessary
    barrier at an old holder keyframe"."""

    DRAWN = (0.20, 0.50, 0.10, 0.10)

    def test_re_dragging_the_frame_an_older_build_propagated_from_carries_the_shot_again(self):
        """The regression itself. carried=0 and window=(61, 79) before the fix; the same track in the
        current shape gave carried=9 and window=(0, 99), so the feature looked as though it simply
        never worked."""
        t = legacy_propagated_track(drag=70)
        out, rep = propagate.propagate(t, 70, self.DRAWN, shot=(0, 100))
        self.assertEqual(rep["window"], (0, 99))
        self.assertEqual(rep["carried"], 9)
        for frame in (0, 30, 60, 80, 90):
            self.assertAlmostEqual(kf(out, frame)["y"], 0.50, places=5, msg=frame)

    def test_the_render_itself_moves_across_the_whole_shot_on_a_legacy_track(self):
        """Read out of the sendcmd script masks.py writes rather than out of this module's own
        arithmetic, because the frozen window reported `ok` and a plausible reason."""
        t = legacy_propagated_track(drag=70)
        frames = (0, 35, 70, 95)
        before = [painted_px(t, f)[1] for f in frames]
        out, rep = propagate.propagate(t, 70, drag_px(t, 70, 0, 120), shot=(0, 100))
        self.assertEqual(rep["carried"], 9)
        for frame, was in zip(frames, before):
            self.assertAlmostEqual(painted_px(out, frame)[1], was + 120, delta=2, msg=frame)

    def test_the_two_legacy_shapes_are_told_apart_by_the_field_the_old_build_did_write(self):
        """`anchor` is the old build's own record of what it was doing: True on the frame it was
        dragged on, False on every keyframe its carry reached. A keyframe with no `anchor` field at
        all predates even that, and is unknowable."""
        derived = {"frame": 50, "x": 0.20, "y": 0.50, "w": 0.10, "h": 0.10,
                   "interpolated": False, "manual": True, "anchor": False}
        dragged = dict(derived, anchor=True)
        unknown = {"frame": 50, "x": 0.20, "y": 0.50, "w": 0.10, "h": 0.10,
                   "interpolated": False, "manual": True}
        mine = propagate.as_keyframe(50, (0.20, 0.50, 0.10, 0.10), anchor=True, origin=10)
        self.assertTrue(propagate.is_legacy_derived(derived))
        self.assertFalse(propagate.is_legacy_drag(derived))
        self.assertTrue(propagate.is_legacy_drag(dragged))
        self.assertFalse(propagate.is_legacy_derived(dragged))
        self.assertFalse(propagate.is_legacy_derived(unknown))
        self.assertFalse(propagate.is_legacy_drag(unknown))
        self.assertFalse(propagate.predates_origin(mine))
        for k in (derived, dragged, unknown):
            self.assertTrue(propagate.is_anchor(k))     # all three are manual work pass2 must keep

    def test_leaving_the_redrawn_keyframe_out_is_still_the_conservative_answer(self):
        """`blocks_correction` is called by two places and read by a third; a caller that cannot say
        what stood at the frame gets the answer that never overwrites anything."""
        derived = {"frame": 50, "x": 0.20, "y": 0.50, "w": 0.10, "h": 0.10,
                   "interpolated": False, "manual": True, "anchor": False}
        drag_at_70 = {"frame": 70, "x": 0.20, "y": 0.50, "w": 0.10, "h": 0.10,
                      "interpolated": False, "manual": True, "anchor": True}
        self.assertTrue(propagate.blocks_correction(derived, 70))
        self.assertFalse(propagate.blocks_correction(derived, 70, drag_at_70))
        self.assertTrue(propagate.blocks_correction(derived, 70, dict(drag_at_70, frame=60)))

    def test_a_legacy_derived_keyframe_still_stops_a_drag_on_a_frame_it_cannot_have_come_from(self):
        """The exemption is only as wide as the evidence. `anchor: True` with no origin says frame 70
        is a frame the old build propagated FROM; frame 35 is not one, so the old build's derived
        keyframes are barriers there — the same answer the identical track in the current shape
        gives, which is the point."""
        t = legacy_propagated_track(drag=70)
        out, rep = propagate.propagate(t, 35, self.DRAWN, shot=(0, 100))
        self.assertEqual(rep["window"], (31, 39))
        self.assertEqual(rep["carried"], 0)
        self.assertAlmostEqual(kf(out, 30)["y"], 0.30, places=5)
        self.assertAlmostEqual(kf(out, 40)["y"], 0.30, places=5)

    def test_a_second_old_correction_still_ends_the_window_at_its_own_drag_frame(self):
        """The guarantee that must not weaken: a hand edit is never overwritten. Two old propagations
        leave two old drag frames, and a re-drag of one must not reach the other, whose delta is
        unrecoverable — the detector's box under it was overwritten years of work ago."""
        t = legacy_propagated_track(drag=70)
        kf(t, 20)["anchor"], kf(t, 20)["y"] = True, 0.42
        out, rep = propagate.propagate(t, 70, self.DRAWN, shot=(0, 100))
        self.assertEqual(rep["window"], (21, 99))
        self.assertEqual(rep["carried"], 6)
        self.assertAlmostEqual(kf(out, 20)["y"], 0.42, places=5)
        self.assertIn("your earlier edit at frame 20", rep["stopped"]["backward"])

    def test_a_keyframe_that_says_only_manual_blocks_even_on_a_track_that_is_otherwise_legacy(self):
        """Where the provenance cannot be told, it is called a hand edit. `manual: True` with no
        `anchor` field is what a hand-drawn box promoted to a keyframe looks like, and nothing in the
        file separates it from an old derived one."""
        t = legacy_propagated_track(drag=70)
        del kf(t, 90)["anchor"]
        out, rep = propagate.propagate(t, 70, self.DRAWN, shot=(0, 100))
        self.assertEqual(rep["window"], (0, 89))
        self.assertEqual(rep["carried"], 8)
        self.assertAlmostEqual(kf(out, 90)["y"], 0.30, places=5)
        self.assertIn("your earlier edit at frame 90", rep["stopped"]["forward"])

    def test_the_double_apply_cannot_return_through_an_older_builds_keyframes(self):
        """The defect the exemption must not trade away, measured 2026-09-23: a delta taken against an
        UNCORRECTED box and added to keyframes that already held an old one put a 272 px box 262 px
        off the subject. Exemption (2) needs one of the old build's own drag frames AT the frame being
        corrected, and box_at measures the delta against that very keyframe — so where the baseline is
        still the detector's box, as here at frame 0, every legacy keyframe holds."""
        t = legacy_propagated_track(drag=70)
        for f in (0, 10):                          # the detector's own boxes, outside the old carry
            kf(t, f)["manual"] = False
            del kf(t, f)["anchor"]
        for f in range(20, 100, 10):               # the old correction, +0.30 already baked in
            kf(t, f)["y"] = 0.60
        out, rep = propagate.propagate(t, 0, (0.20, 0.60, 0.10, 0.10), shot=(0, 100))
        self.assertEqual(rep["window"], (0, 19))
        self.assertEqual(rep["carried"], 1)
        for f in range(20, 100, 10):
            self.assertAlmostEqual(kf(out, f)["y"], 0.60, places=5, msg=f)

    def test_the_holder_a_backward_edit_plants_over_legacy_geometry_copies_its_provenance(self):
        """A holder claims nothing of its own, so it must not become a barrier its source is not.
        The only origin available to it is its own frame, and writing that would turn a box an older
        build merely DERIVED into a keyframe only a drag on that exact frame can pass — the frozen
        track again, one frame from where the reviewer is working, on a keyframe this module wrote."""
        t = legacy_propagated_track(drag=70)
        out, _rep = propagate.propagate(t, 45, self.DRAWN, scope=propagate.BACKWARD, shot=(0, 100))
        holder = kf(out, 46)
        self.assertIsNotNone(holder)
        self.assertTrue(holder["manual"])
        self.assertNotIn("origin", holder)
        self.assertTrue(propagate.is_legacy_derived(holder))
        self.assertFalse(propagate.blocks_correction(holder, 70, kf(t, 70)))

    def test_the_holder_over_a_hand_drawn_box_is_still_a_barrier(self):
        """The other half of copying provenance exactly: a holder over an old build's DRAG frame, or
        over a keyframe that says only `manual`, inherits the barrier."""
        t = legacy_propagated_track(drag=40)
        out, _rep = propagate.propagate(t, 45, self.DRAWN, scope=propagate.BACKWARD, shot=(0, 100))
        holder = kf(out, 46)
        self.assertTrue(propagate.is_legacy_drag(holder))
        self.assertTrue(propagate.blocks_correction(holder, 70, kf(t, 70)))

    def test_the_report_no_longer_calls_an_older_builds_derived_keyframe_your_earlier_edit(self):
        """Nothing in `stopped` distinguished the two, so the frozen track read as normal behaviour:
        two sentences naming edits the reviewer could not remember making, on a shot he had dragged
        once."""
        t = legacy_propagated_track(drag=70)
        _out, rep = propagate.propagate(t, 35, self.DRAWN, shot=(0, 100))
        for side in ("forward", "backward"):
            self.assertIn("an older build derived", rep["stopped"][side], side)
            self.assertNotIn("your earlier edit", rep["stopped"][side], side)

    def test_window_for_dates_the_drag_from_the_track_when_it_is_not_told(self):
        """A UI asking what a drag WOULD carry has only the pre-edit track, where the keyframe at the
        frame is still the old build's. propagate has to pass it explicitly instead, because by the
        time it asks, that keyframe is already the new one."""
        t = legacy_propagated_track(drag=70)
        self.assertEqual(propagate.window_for(t, 70, propagate.BOTH, (0, 100))[:2], (0, 99))
        self.assertEqual(propagate.window_for(t, 35, propagate.BOTH, (0, 100))[:2], (31, 39))


if __name__ == "__main__":
    unittest.main()
