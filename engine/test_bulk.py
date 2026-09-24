"""Bulk actions on the review queue, and the undo that makes them safe to offer.

The scenario the tests are built around is the measured one: 318 moments carrying the same label in
one episode, a handful of which Adam had already decided by hand before he reached for a bulk action.
Every test here is about one of the two ways that goes wrong — a bulk that decides more than it was
asked to, or an undo that puts back something other than what was there."""

import unittest

import bulk
import segmap


def mom(mid, cat="nudity", label="FEMALE_BREAST_EXPOSED", a=100, b=200, shot=3,
        severity=4, confidence=0.7, bucket="review", decision="pending", source=None):
    """One moment, built through segmap.new_moment so the field names stay honest."""
    m = segmap.new_moment(mid, cat, label, a, b, shot, severity=severity,
                          confidence=confidence, bucket=bucket)
    m["decision"] = decision
    m["decision_source"] = source
    return m


def film(*moments):
    """A segment map holding `moments` and nothing else that matters here."""
    sm = segmap.new_map("fp", "episode.mkv", 1320.0, "24000/1001", 3840, 2160)
    sm["moments"] = list(moments)
    return sm


def episode_with_318(hand_decided=0):
    """The measured queue: 318 FEMALE_BREAST_EXPOSED moments across 30 shots.

    `hand_decided` of them already carry a decision Adam made himself, which is the state a real
    review is in by the time he gets tired of pressing the same key."""
    moments = []
    for i in range(318):
        m = mom("m%03d" % i, a=100 + 40 * i, b=130 + 40 * i, shot=i % 30)
        if i < hand_decided:
            m["decision"] = "doesnt_count"
            m["decision_source"] = "me"
        moments.append(m)
    return film(*moments)


class SelectionTests(unittest.TestCase):
    """What `select` will and will not hand to a bulk apply."""

    def setUp(self):
        self.moments = [
            mom("a", label="FEMALE_BREAST_EXPOSED", a=0, b=100, shot=0, severity=4,
                confidence=0.90, bucket="high_confidence"),
            mom("b", label="BUTTOCKS_EXPOSED", a=100, b=200, shot=1, severity=3,
                confidence=0.40, bucket="review"),
            mom("c", cat="language", label="profanity", a=200, b=210, shot=2, severity=2,
                confidence=0.99, bucket="review"),
            mom("d", label="FEMALE_BREAST_EXPOSED", a=300, b=900, shot=3, severity=4,
                confidence=0.20, bucket="low_confidence", decision="black_box", source="me"),
        ]

    def test_no_predicate_at_all_selects_nothing(self):
        """The whole-film selection is the footgun. An unfilled filter field must not produce it."""
        self.assertEqual(bulk.select(self.moments), [])

    def test_a_misspelled_predicate_is_a_TypeError_not_a_whole_film_selection(self):
        """With **kwargs, `labl=` would have been silently ignored and every moment selected."""
        with self.assertRaises(TypeError):
            bulk.select(self.moments, labl="FEMALE_BREAST_EXPOSED")

    def test_selecting_by_label_returns_only_that_label(self):
        self.assertEqual(bulk.select(self.moments, label="FEMALE_BREAST_EXPOSED"), ["a", "d"])

    def test_a_collection_of_labels_is_one_selection(self):
        """Otherwise a caller unions two selections by hand, which is where an OR creeps into a
        module whose predicates are documented as AND."""
        got = bulk.select(self.moments, label=("BUTTOCKS_EXPOSED", "profanity"))
        self.assertEqual(got, ["b", "c"])

    def test_predicates_combine_with_AND(self):
        self.assertEqual(bulk.select(self.moments, label="FEMALE_BREAST_EXPOSED",
                                     bucket="high_confidence"), ["a"])

    def test_selecting_by_category_and_by_bucket(self):
        self.assertEqual(bulk.select(self.moments, category="language"), ["c"])
        self.assertEqual(bulk.select(self.moments, bucket=("review", "low_confidence")),
                         ["b", "c", "d"])

    def test_selecting_by_current_decision_finds_the_undecided_ones(self):
        """"Everything I have not looked at yet" is the most useful bulk selection there is."""
        self.assertEqual(bulk.select(self.moments, decision="pending"), ["a", "b", "c"])

    def test_a_moment_with_no_decision_field_counts_as_pending(self):
        """A map written before the field existed must not become unselectable."""
        m = mom("z")
        del m["decision"]
        self.assertEqual(bulk.select([m], decision="pending"), ["z"])

    def test_severity_bounds_are_inclusive(self):
        self.assertEqual(bulk.select(self.moments, severity_min=4), ["a", "d"])
        self.assertEqual(bulk.select(self.moments, severity_max=2), ["c"])
        self.assertEqual(bulk.select(self.moments, severity_min=3, severity_max=3), ["b"])

    def test_confidence_bounds_are_inclusive_and_a_zero_bound_is_a_bound(self):
        """`confidence_min=0.0` is falsy — a truthiness test here would drop the predicate and
        widen the selection to the whole film."""
        self.assertEqual(bulk.select(self.moments, confidence_max=0.40), ["b", "d"])
        self.assertEqual(bulk.select(self.moments, confidence_min=0.0, confidence_max=0.20), ["d"])

    def test_selecting_by_shot_id_including_shot_zero(self):
        """Shot 0 is falsy and is a real shot — the first one in the film."""
        self.assertEqual(bulk.select(self.moments, shot_id=0), ["a"])
        self.assertEqual(bulk.select(self.moments, shot_id=(1, 2)), ["b", "c"])

    def test_a_frame_range_selects_by_overlap_not_containment(self):
        """A long moment straddling the edge of the span is visible inside it. Containment would
        exclude exactly the long moments, which are the ones most worth bulk-deciding."""
        self.assertEqual(bulk.select(self.moments, frames=(350, 400)), ["d"])
        self.assertEqual(bulk.select(self.moments, frames=(95, 105)), ["a", "b"])

    def test_a_frame_range_is_half_open(self):
        """[start, end) everywhere in this codebase; an off-by-one here would grab the next shot."""
        self.assertEqual(bulk.select(self.moments, frames=(0, 100)), ["a"])
        self.assertEqual(bulk.select(self.moments, frames=(100, 101)), ["b"])

    def test_a_zero_length_moment_is_still_selectable_by_frame_range(self):
        """A degenerate span would fail every interval test and be permanently unreachable — the
        exact shape of silent hole this codebase keeps finding in production."""
        m = mom("zero", a=500, b=500)
        self.assertEqual(bulk.select([m], frames=(400, 600)), ["zero"])
        self.assertEqual(bulk.select([m], frames=(501, 600)), [])

    def test_ids_come_back_in_map_order(self):
        """The order the reviewer sees. A set would reorder the confirm list between polls."""
        self.assertEqual(bulk.select(self.moments, severity_min=0), ["a", "b", "c", "d"])

    def test_a_moment_without_an_id_is_skipped_rather_than_selected_as_None(self):
        """An unaddressable moment in a selection becomes a phantom "missing" id in the record."""
        nameless = mom("x")
        nameless["id"] = None
        self.assertEqual(bulk.select([nameless], severity_min=0), [])

    def test_an_empty_moment_list_selects_nothing_without_raising(self):
        self.assertEqual(bulk.select([], label="anything"), [])
        self.assertEqual(bulk.select(None, label="anything"), [])


class GroupTests(unittest.TestCase):
    """The rows the bulk screen offers — the 318 made visible."""

    def test_the_biggest_group_is_first_and_carries_its_counts(self):
        sm = episode_with_318(hand_decided=18)
        sm["moments"].append(mom("lang", cat="language", label="profanity", severity=2))
        rows = bulk.groups(sm["moments"])
        self.assertEqual(rows[0]["label"], "FEMALE_BREAST_EXPOSED")
        self.assertEqual(rows[0]["total"], 318)
        self.assertEqual(rows[0]["pending"], 300)
        self.assertEqual(rows[0]["decided"], 18)
        self.assertEqual(rows[0]["manual"], 18)

    def test_a_rule_applied_decision_is_not_counted_as_manual(self):
        """`manual` drives the "18 of these you decided yourself" warning; counting profile
        defaults in it would make every bulk look like it was overwriting hand work."""
        sm = film(mom("a", decision="black_box", source="profile"),
                  mom("b", decision="black_box", source="bulk_rule"))
        self.assertEqual(bulk.groups(sm["moments"])[0]["manual"], 0)

    def test_groups_are_split_by_category_as_well_as_label(self):
        rows = bulk.groups([mom("a", cat="nudity", label="x"), mom("b", cat="violence", label="x")])
        self.assertEqual(len(rows), 2)


class PreviewTests(unittest.TestCase):
    """What the confirm step shows, and that showing it changes nothing."""

    def setUp(self):
        self.sm = film(
            mom("pending1"),
            mom("pending2"),
            mom("already", decision="black_box", source="bulk_rule"),
            mom("manual", decision="doesnt_count", source="me"),
            mom("word", cat="language", label="profanity", severity=2),
        )

    def test_preview_does_not_change_a_single_moment(self):
        """The whole point of a separate call. A preview that wrote would make the confirm dialog
        the thing it was meant to protect against."""
        snapshot = [(m["id"], m["decision"], m["decision_source"]) for m in self.sm["moments"]]
        bulk.preview(self.sm["moments"], ["pending1", "manual"], "black_box")
        after = [(m["id"], m["decision"], m["decision_source"]) for m in self.sm["moments"]]
        self.assertEqual(snapshot, after)

    def test_it_splits_would_change_from_already_decided(self):
        rep = bulk.preview(self.sm["moments"], ["pending1", "pending2", "already"], "black_box")
        self.assertEqual(rep["change"], ["pending1", "pending2"])
        self.assertEqual(rep["already"], ["already"])

    def test_a_decision_that_does_nothing_for_the_category_is_refused_not_listed_as_a_change(self):
        """segmap.decision_fits is the authority. A `mute` on a nudity moment silenced 16.7 seconds
        of dialogue and left the nudity visible while every gate reported the film ready."""
        rep = bulk.preview(self.sm["moments"], ["pending1", "word"], "mute")
        self.assertEqual(rep["inert"], ["pending1"])
        self.assertEqual(rep["change"], ["word"])

    def test_the_mirror_case_is_refused_too(self):
        """`black_box` on a language moment ships the profanity unmuted."""
        rep = bulk.preview(self.sm["moments"], ["word"], "black_box")
        self.assertEqual(rep["inert"], ["word"])
        self.assertEqual(rep["change"], [])

    def test_bulk_setting_pending_is_refused_because_pending_is_not_a_decision(self):
        """Clearing decisions in bulk is undo's job, which restores the exact prior value. Writing
        `pending` over a real decision is the data loss this module exists to prevent."""
        rep = bulk.preview(self.sm["moments"], ["already", "manual"], "pending")
        self.assertEqual(rep["change"], [])
        self.assertEqual(len(rep["inert"]), 2)

    def test_a_hand_decision_is_reported_and_excluded_by_default(self):
        rep = bulk.preview(self.sm["moments"], ["pending1", "manual"], "black_box")
        self.assertEqual(rep["protected"], ["manual"])
        self.assertEqual(rep["change"], ["pending1"])

    def test_with_force_a_hand_decision_is_both_counted_and_still_named(self):
        """The UI needs the true total AND the number of your own decisions it overwrites."""
        rep = bulk.preview(self.sm["moments"], ["pending1", "manual"], "black_box", force=True)
        self.assertEqual(rep["change"], ["pending1", "manual"])
        self.assertEqual(rep["protected"], ["manual"])

    def test_a_hand_decision_already_at_that_decision_is_a_no_op_not_a_conflict(self):
        """Reporting it as a conflict would teach the reviewer to force a bulk that never needed
        forcing, and the habit is what eventually overwrites something real."""
        sm = film(mom("m", decision="black_box", source="me"))
        rep = bulk.preview(sm["moments"], ["m"], "black_box")
        self.assertEqual(rep["already"], ["m"])
        self.assertEqual(rep["protected"], [])

    def test_an_id_that_is_not_in_the_map_is_reported_not_dropped(self):
        """Silently dropping it means a selection made against a stale poll looks like it applied."""
        rep = bulk.preview(self.sm["moments"], ["pending1", "ghost"], "black_box")
        self.assertEqual(rep["missing"], ["ghost"])
        self.assertEqual(rep["change"], ["pending1"])

    def test_a_duplicated_id_is_counted_once(self):
        rep = bulk.preview(self.sm["moments"], ["pending1", "pending1"], "black_box")
        self.assertEqual(rep["change"], ["pending1"])

    def test_an_empty_selection_previews_as_nothing_rather_than_raising(self):
        rep = bulk.preview(self.sm["moments"], [], "black_box")
        self.assertEqual(rep["change"], [])

    def test_an_unknown_decision_raises_instead_of_reporting_nothing_to_do(self):
        """A report of zeroes would present a caller bug as a legitimate no-op."""
        with self.assertRaises(ValueError):
            bulk.preview(self.sm["moments"], ["pending1"], "obliterate")

    def test_the_description_names_every_refusal(self):
        rep = bulk.preview(self.sm["moments"], ["pending1", "already", "manual", "word", "ghost"],
                           "black_box")
        text = bulk.describe(rep)
        self.assertIn("1 moment(s) would become black_box", text)
        self.assertIn("1 already black_box", text)
        self.assertIn("does nothing for their category", text)
        self.assertIn("decided them by hand", text)
        self.assertIn("not in this film's map", text)

    def test_the_description_leaves_out_the_zeroes(self):
        """A confirm line listing four zeroes is a line nobody reads, and this one has to be."""
        rep = bulk.preview(self.sm["moments"], ["pending1"], "black_box")
        self.assertEqual(bulk.describe(rep), "1 moment(s) would become black_box")


class ApplyTests(unittest.TestCase):
    """Writing the decision, and everything it must refuse to write."""

    def setUp(self):
        self.sm = film(
            mom("p1"),
            mom("p2"),
            mom("manual", decision="doesnt_count", source="me"),
            mom("word", cat="language", label="profanity", severity=2),
        )

    def _by_id(self, mid):
        return [m for m in self.sm["moments"] if m["id"] == mid][0]

    def test_it_writes_the_decision_and_the_source_to_the_selected_moments_only(self):
        bulk.apply(self.sm, ["p1"], "black_box")
        self.assertEqual(self._by_id("p1")["decision"], "black_box")
        self.assertEqual(self._by_id("p1")["decision_source"], "bulk_rule")
        self.assertEqual(self._by_id("p2")["decision"], "pending")

    def test_the_default_source_is_bulk_rule_not_me(self):
        """Recording a group action as a per-moment human judgement would make every later bulk
        refuse to touch it — a small lie with a real consequence."""
        _sm, rec = bulk.apply(self.sm, ["p1"], "black_box")
        self.assertEqual(rec["source"], "bulk_rule")

    def test_it_returns_the_same_map_object_not_a_copy(self):
        """A copy would silently diverge from the map the review UI is reading."""
        out, _rec = bulk.apply(self.sm, ["p1"], "black_box")
        self.assertIs(out, self.sm)

    def test_a_hand_decision_is_never_overwritten_by_a_default_bulk(self):
        """The rule the module exists to enforce: a coarse rule does not get to overrule a person
        who looked at that one moment."""
        _sm, rec = bulk.apply(self.sm, ["p1", "manual"], "black_box")
        self.assertEqual(self._by_id("manual")["decision"], "doesnt_count")
        self.assertEqual(self._by_id("manual")["decision_source"], "me")
        self.assertEqual(rec["skipped"]["protected"], ["manual"])
        self.assertEqual(rec["applied"], 1)

    def test_force_overwrites_a_hand_decision_and_still_captures_the_prior_value(self):
        """Forcing is allowed. Forcing without a way back is not."""
        _sm, rec = bulk.apply(self.sm, ["manual"], "black_box", force=True)
        self.assertEqual(self._by_id("manual")["decision"], "black_box")
        self.assertEqual(rec["before"],
                         [{"id": "manual", "decision": "doesnt_count", "decision_source": "me"}])
        self.assertEqual(rec["overwrote_manual"], ["manual"])

    def test_a_profile_decision_is_not_protected(self):
        """`profile` and `bulk_rule` were applied by a rule, and another rule may supersede them."""
        sm = film(mom("m", decision="black_box", source="profile"))
        bulk.apply(sm, ["m"], "blackout")
        self.assertEqual(sm["moments"][0]["decision"], "blackout")

    def test_an_ill_fitting_decision_is_refused_and_reported(self):
        _sm, rec = bulk.apply(self.sm, ["p1", "word"], "mute")
        self.assertEqual(self._by_id("p1")["decision"], "pending")
        self.assertEqual(self._by_id("word")["decision"], "mute")
        self.assertEqual(rec["skipped"]["inert"], ["p1"])

    def test_applying_the_same_decision_twice_changes_nothing_the_second_time(self):
        bulk.apply(self.sm, ["p1"], "black_box")
        _sm, rec = bulk.apply(self.sm, ["p1"], "black_box")
        self.assertEqual(rec["applied"], 0)
        self.assertEqual(rec["skipped"]["already"], ["p1"])

    def test_a_second_apply_does_not_rewrite_the_source_of_a_moment_already_at_that_decision(self):
        """It would change whether a later bulk may overwrite it while changing nothing visible on
        the card — an invisible edit to the one field that protects Adam's own work."""
        bulk.apply(self.sm, ["p1"], "black_box", source="me")
        bulk.apply(self.sm, ["p1"], "black_box", source="bulk_rule")
        self.assertEqual(self._by_id("p1")["decision_source"], "me")

    def test_ids_that_are_not_in_the_map_are_reported_in_the_record(self):
        _sm, rec = bulk.apply(self.sm, ["p1", "ghost1", "ghost2"], "black_box")
        self.assertEqual(rec["skipped"]["missing"], ["ghost1", "ghost2"])
        self.assertEqual(rec["applied"], 1)

    def test_an_empty_selection_still_returns_a_record(self):
        """A caller that only sometimes gets a record is a caller that sometimes forgets to push
        one, and the missing push is invisible until the undo is needed."""
        _sm, rec = bulk.apply(self.sm, [], "black_box")
        self.assertEqual(rec["kind"], bulk.RECORD_KIND)
        self.assertEqual(rec["applied"], 0)
        self.assertEqual(rec["before"], [])

    def test_an_unknown_source_raises_rather_than_being_stored(self):
        """A stored typo would read as "not a human decision" forever, so the next bulk would
        overwrite work this one was told to attribute to a person."""
        with self.assertRaises(ValueError):
            bulk.apply(self.sm, ["p1"], "black_box", source="adam")

    def test_an_unknown_decision_raises(self):
        with self.assertRaises(ValueError):
            bulk.apply(self.sm, ["p1"], "erase")

    def test_a_map_with_no_moments_applies_nothing_without_raising(self):
        sm = film()
        _out, rec = bulk.apply(sm, ["whatever"], "black_box")
        self.assertEqual(rec["skipped"]["missing"], ["whatever"])


class UndoTests(unittest.TestCase):
    """Putting back exactly what was there — the reason a bulk action is offerable at all."""

    def setUp(self):
        self.sm = film(
            mom("was_pending"),
            mom("was_profile", decision="blackout", source="profile"),
            mom("was_bulk", decision="doesnt_count", source="bulk_rule"),
        )

    def _pair(self, mid):
        m = [x for x in self.sm["moments"] if x["id"] == mid][0]
        return (m["decision"], m["decision_source"])

    def test_undo_restores_the_exact_prior_decision_AND_source_for_every_moment(self):
        """Not the decision alone. The source is what decides whether the next bulk may touch it."""
        _sm, rec = bulk.apply(self.sm, ["was_pending", "was_profile", "was_bulk"], "black_box")
        ok, why = bulk.undo(self.sm, rec)
        self.assertTrue(ok, why)
        self.assertEqual(self._pair("was_pending"), ("pending", None))
        self.assertEqual(self._pair("was_profile"), ("blackout", "profile"))
        self.assertEqual(self._pair("was_bulk"), ("doesnt_count", "bulk_rule"))

    def test_a_moment_that_was_pending_goes_back_to_pending_with_no_source(self):
        """Leaving a source behind on a pending moment would make a future bulk skip it for the rest
        of the film's life."""
        _sm, rec = bulk.apply(self.sm, ["was_pending"], "black_box")
        bulk.undo(self.sm, rec)
        self.assertEqual(self._pair("was_pending"), ("pending", None))

    def test_undo_does_not_flatten_everything_to_pending(self):
        """Restoring to `pending` when the prior value was a real decision is data loss wearing the
        costume of a fix — it looks identical in the UI to a correct undo."""
        _sm, rec = bulk.apply(self.sm, ["was_profile"], "black_box")
        bulk.undo(self.sm, rec)
        self.assertNotEqual(self._pair("was_profile")[0], "pending")

    def test_undo_says_how_many_it_restored(self):
        _sm, rec = bulk.apply(self.sm, ["was_pending", "was_profile"], "black_box")
        _ok, why = bulk.undo(self.sm, rec)
        self.assertIn("restored 2 moment(s)", why)

    def test_undoing_twice_is_a_no_op_that_says_so(self):
        """The dangerous version writes the prior values over whatever is there now, which is how a
        second press of the undo key would silently revert a decision made after the first."""
        _sm, rec = bulk.apply(self.sm, ["was_pending"], "black_box")
        self.assertTrue(bulk.undo(self.sm, rec)[0])
        self.sm["moments"][0]["decision"] = "blackout"
        self.sm["moments"][0]["decision_source"] = "me"
        ok, why = bulk.undo(self.sm, rec)
        self.assertFalse(ok)
        self.assertIn("already undone", why)
        self.assertEqual(self._pair("was_pending"), ("blackout", "me"))

    def test_a_moment_decided_again_after_the_bulk_is_left_alone_and_reported(self):
        """Undo has no business resurrecting a stale value over a newer choice, and it must say that
        it did not rather than reporting a clean undo."""
        _sm, rec = bulk.apply(self.sm, ["was_pending", "was_profile"], "black_box")
        self.sm["moments"][0]["decision"] = "skip"
        self.sm["moments"][0]["decision_source"] = "me"
        ok, why = bulk.undo(self.sm, rec)
        self.assertTrue(ok)
        self.assertEqual(self._pair("was_pending"), ("skip", "me"))
        self.assertIn("decided again after the bulk", why)
        self.assertEqual(rec["drifted"], ["was_pending"])

    def test_a_drifted_record_stays_undoable_so_the_rest_can_be_forced(self):
        """The caller shows the count and asks; the retry must still be available."""
        _sm, rec = bulk.apply(self.sm, ["was_pending", "was_profile"], "black_box")
        self.sm["moments"][0]["decision"] = "skip"
        bulk.undo(self.sm, rec)
        self.assertFalse(rec["undone"])
        ok, _why = bulk.undo(self.sm, rec, force=True)
        self.assertTrue(ok)
        self.assertEqual(self._pair("was_pending"), ("pending", None))

    def test_a_moment_that_has_left_the_map_is_reported_not_crashed_on(self):
        """A re-derivation can drop a moment between the bulk and the undo, and an undo that raises
        there leaves the rest of the film half restored."""
        _sm, rec = bulk.apply(self.sm, ["was_pending", "was_profile"], "black_box")
        self.sm["moments"] = [m for m in self.sm["moments"] if m["id"] != "was_pending"]
        ok, why = bulk.undo(self.sm, rec)
        self.assertTrue(ok)
        self.assertIn("no longer in this map", why)
        self.assertEqual(self._pair("was_profile"), ("blackout", "profile"))

    def test_undoing_an_empty_record_completes_and_restores_nothing(self):
        _sm, rec = bulk.apply(self.sm, [], "black_box")
        ok, why = bulk.undo(self.sm, rec)
        self.assertTrue(ok)
        self.assertIn("restored 0 moment(s)", why)

    def test_something_that_is_not_a_record_is_refused(self):
        self.assertFalse(bulk.undo(self.sm, {"kind": "something_else"})[0])
        self.assertFalse(bulk.undo(self.sm, None)[0])


class UndoStackTests(unittest.TestCase):
    """Several bulk actions, stepped back most recent first."""

    def setUp(self):
        self.sm = film(mom("a"), mom("b"), mom("c"))
        self.stack = bulk.new_stack()

    def _decisions(self):
        return [(m["id"], m["decision"], m["decision_source"]) for m in self.sm["moments"]]

    def test_two_actions_undone_in_order_restore_the_original_state_exactly(self):
        """The property that matters: a review session can be walked backwards to where it started."""
        start = self._decisions()
        _sm, r1 = bulk.apply(self.sm, ["a", "b"], "black_box")
        bulk.push(self.stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["b", "c"], "blackout")
        bulk.push(self.stack, r2)
        self.assertTrue(bulk.undo_last(self.sm, self.stack)[0])
        self.assertTrue(bulk.undo_last(self.sm, self.stack)[0])
        self.assertEqual(self._decisions(), start)

    def test_undo_last_takes_the_most_recent_action_first(self):
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["b"], "blackout")
        bulk.push(self.stack, r2)
        bulk.undo_last(self.sm, self.stack)
        self.assertTrue(r2["undone"])
        self.assertFalse(r1["undone"])

    def test_depth_counts_only_what_can_still_be_stepped_back(self):
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        self.assertEqual(bulk.depth(self.stack), 1)
        bulk.undo_last(self.sm, self.stack)
        self.assertEqual(bulk.depth(self.stack), 0)

    def test_an_undone_record_is_kept_as_the_log_of_what_happened(self):
        """A popped record cannot be shown in the UI as "undone", and what a bulk pass did to the
        film is the thing most worth being able to read back."""
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        bulk.undo_last(self.sm, self.stack)
        self.assertEqual(len(self.stack["records"]), 1)

    def test_undoing_out_of_order_refuses_rather_than_resurrecting_a_stale_value(self):
        """`a` was black_box then blackout. Undoing the FIRST action would put back `pending` and
        lose the second decision entirely."""
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        _sm, r2 = bulk.apply(self.sm, ["a"], "blackout")
        ok, why = bulk.undo(self.sm, r1)
        self.assertTrue(ok)
        self.assertEqual(self.sm["moments"][0]["decision"], "blackout")
        self.assertIn("decided again after the bulk", why)
        self.assertEqual(r2["undone"], False)

    def test_nothing_to_undo_says_so(self):
        self.assertEqual(bulk.undo_last(self.sm, self.stack), (False, "nothing to undo"))

    def test_the_stack_is_bounded_and_admits_what_it_dropped(self):
        """An unbounded log pinning every prior decision of a 318-moment film grows for the length of
        a session. Dropping silently would offer an undo that cannot happen."""
        stack = bulk.new_stack(limit=2)
        for i in range(4):
            _sm, rec = bulk.apply(self.sm, ["a"], "black_box" if i % 2 else "blackout")
            bulk.push(stack, rec)
        self.assertEqual(len(stack["records"]), 2)
        self.assertEqual(stack["dropped"], 2)

    def test_an_empty_bounded_stack_that_dropped_records_says_that_too(self):
        stack = bulk.new_stack(limit=1)
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["b"], "black_box")
        bulk.push(stack, r2)
        bulk.undo_last(self.sm, stack)
        ok, why = bulk.undo_last(self.sm, stack)
        self.assertFalse(ok)
        self.assertIn("fell off the end", why)

    def test_pushing_something_that_is_not_a_record_raises_at_the_push(self):
        """The bug belongs where it was introduced, not at the undo, where it would surface in the
        middle of recovering from something else."""
        with self.assertRaises(ValueError):
            bulk.push(self.stack, {"decision": "black_box"})


class MeasuredEpisodeTests(unittest.TestCase):
    """The case this module was written for: 318 detections of one label in one episode."""

    def test_one_bulk_action_decides_three_hundred_and_skips_the_eighteen_he_did_himself(self):
        sm = episode_with_318(hand_decided=18)
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED", decision="pending")
        self.assertEqual(len(ids), 300)
        rep = bulk.preview(sm["moments"], ids, "black_box")
        self.assertEqual(len(rep["change"]), 300)
        _sm, rec = bulk.apply(sm, ids, "black_box")
        self.assertEqual(rec["applied"], 300)
        hand = [m for m in sm["moments"] if m["decision_source"] == "me"]
        self.assertEqual(len(hand), 18)
        self.assertTrue(all(m["decision"] == "doesnt_count" for m in hand))

    def test_selecting_the_whole_group_reports_the_eighteen_instead_of_touching_them(self):
        sm = episode_with_318(hand_decided=18)
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED")
        _sm, rec = bulk.apply(sm, ids, "black_box")
        self.assertEqual(rec["applied"], 300)
        self.assertEqual(len(rec["skipped"]["protected"]), 18)

    def test_the_bulk_closes_the_gate_and_the_undo_reopens_it(self):
        """Integration with the gate that actually ships the film: segmap.ready_for_pass2 must go
        green because 318 real decisions exist, and must go back to red when they are undone."""
        sm = episode_with_318()
        self.assertFalse(segmap.ready_for_pass2(sm)[0])
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED")
        _sm, rec = bulk.apply(sm, ids, "black_box")
        ok, why = segmap.ready_for_pass2(sm)
        self.assertTrue(ok, why)
        bulk.undo(sm, rec)
        self.assertFalse(segmap.ready_for_pass2(sm)[0])

    def test_a_bulk_cannot_make_the_gate_pass_with_an_inert_decision(self):
        """`mute` over 318 nudity moments is the fastest possible way to reproduce the incident that
        shipped a film reading as reviewed with the nudity fully visible."""
        sm = episode_with_318()
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED")
        _sm, rec = bulk.apply(sm, ids, "mute")
        self.assertEqual(rec["applied"], 0)
        self.assertEqual(len(rec["skipped"]["inert"]), 318)
        self.assertFalse(segmap.ready_for_pass2(sm)[0])

    def test_undoing_all_three_hundred_and_eighteen_restores_every_prior_value(self):
        sm = episode_with_318(hand_decided=18)
        before = [(m["id"], m["decision"], m["decision_source"]) for m in sm["moments"]]
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED")
        _sm, rec = bulk.apply(sm, ids, "black_box")
        ok, why = bulk.undo(sm, rec)
        self.assertTrue(ok, why)
        after = [(m["id"], m["decision"], m["decision_source"]) for m in sm["moments"]]
        self.assertEqual(before, after)

    def test_a_shot_range_bulk_touches_only_that_stretch_of_the_film(self):
        """The other real bulk shape: one scene, decided in one keystroke."""
        sm = episode_with_318()
        ids = bulk.select(sm["moments"], frames=(100, 500))
        self.assertEqual(len(ids), 10)
        bulk.apply(sm, ids, "black_box")
        decided = [m for m in sm["moments"] if m["decision"] != "pending"]
        self.assertEqual(len(decided), 10)


if __name__ == "__main__":
    unittest.main()
