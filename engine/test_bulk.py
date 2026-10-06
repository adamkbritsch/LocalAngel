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

    def test_an_empty_frame_span_selects_nothing(self):
        """[500, 500) is the empty set, and it returned every moment straddling frame 500 — while
        the same call against a zero-length moment AT 500 correctly returned nothing."""
        ms = [mom("long", a=0, b=1000), mom("zero", a=500, b=500)]
        self.assertEqual(bulk.select(ms, frames=(500, 500)), [])
        self.assertEqual(bulk.select(self.moments, frames=(0, 0)), [])

    def test_a_reversed_frame_span_selects_nothing_rather_than_the_longest_moment(self):
        """A right-to-left drag returned only the moments containing the whole reversed range and
        dropped every moment inside the dragged region; describe() then reported that count as
        "would become blackout". Not normalised on purpose — see _overlaps."""
        ms = [mom("long", a=0, b=1000), mom("mid", a=400, b=500), mom("late", a=900, b=950)]
        self.assertEqual(bulk.select(ms, frames=(900, 300)), [])
        self.assertEqual(bulk.select(ms, frames=(300, 900)), ["long", "mid"])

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

    def test_a_pending_moment_carrying_a_human_source_is_not_protected_from_a_bulk(self):
        """is_deliberate needs BOTH halves, and nothing pinned the decision half: a leftover
        `decision_source` on a moment with no decision would veto every later bulk on it."""
        sm = film(mom("stale", decision="pending", source="me"))
        self.assertFalse(bulk.is_deliberate(sm["moments"][0]))
        rep = bulk.preview(sm["moments"], ["stale"], "black_box")
        self.assertEqual(rep["change"], ["stale"])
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

    def test_a_forced_apply_does_not_also_list_the_hand_decisions_it_overwrote_as_skipped(self):
        """Nothing pinned the emptying of skipped["protected"] under force, so the record could
        claim it skipped the very moments it overwrote. `overwrote_manual` is where they belong."""
        _sm, rec = bulk.apply(self.sm, ["p1", "manual"], "black_box", force=True)
        self.assertEqual(rec["skipped"]["protected"], [])
        self.assertEqual(rec["overwrote_manual"], ["manual"])
        self.assertEqual(rec["applied"], 2)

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

    def test_a_moment_whose_source_alone_changed_since_the_bulk_is_left_alone(self):
        """Nothing pinned the SOURCE half of the drift check: with it gone, undo reverted a moment
        the reviewer had re-confirmed by hand and reported a clean undo."""
        _sm, rec = bulk.apply(self.sm, ["was_pending", "was_profile"], "black_box")
        # Exactly what dashboard/server.py writes when the reviewer re-affirms the SAME decision on
        # a card: the decision does not move, the source becomes "me".
        self.sm["moments"][0]["decision_source"] = "me"
        ok, why = bulk.undo(self.sm, rec)
        self.assertTrue(ok, why)
        self.assertEqual(self._pair("was_pending"), ("black_box", "me"))
        self.assertEqual(rec["drifted"], ["was_pending"])
        self.assertIn("decided again after the bulk", why)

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

    def test_undo_last_walks_an_A_B_A_sequence_back_newest_first(self):
        """The ordering guarantee lives in the stack, not in the drift rule. When a later bulk wrote
        the same (decision, source) pair as an earlier one, undo(sm, earlier) finds no drift and
        discards the later bulk silently; undo_last is the path that cannot do that."""
        start = self._decisions()
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["a"], "blackout")
        bulk.push(self.stack, r2)
        _sm, r3 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r3)
        self.assertEqual(bulk.depth(self.stack), 3)
        for _ in range(3):
            ok, why = bulk.undo_last(self.sm, self.stack)
            self.assertTrue(ok, why)
        self.assertEqual(self._decisions(), start)
        self.assertEqual(bulk.depth(self.stack), 0)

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


class PartialUndoTests(unittest.TestCase):
    """A second undo of a record the first undo could only partly step back.

    The bug: undo marked nothing, so the second pass re-examined every moment the first pass had
    restored, found it at its restored value rather than at the one the bulk wrote, and called it
    drift. The false count is what the reviewer is then asked to force over."""

    def setUp(self):
        self.sm = film(mom("x"), mom("y"), mom("z"))

    def _pair(self, mid):
        m = [x for x in self.sm["moments"] if x["id"] == mid][0]
        return (m["decision"], m["decision_source"])

    def _reaffirm(self, mid):
        """What dashboard/server.py:299-300 writes when the reviewer re-affirms the SAME decision on
        a card: the decision does not move, the source becomes "me". That reads as drift."""
        m = [x for x in self.sm["moments"] if x["id"] == mid][0]
        m["decision_source"] = "me"

    def test_a_second_undo_does_not_call_the_moments_the_first_undo_restored_drift(self):
        """It reported 2 drifted where 1 had drifted — a false statement about y, and a force
        granted on that number overwrites the one hand decision the drift rule exists to protect."""
        _sm, rec = bulk.apply(self.sm, ["x", "y"], "black_box")
        self._reaffirm("x")
        bulk.undo(self.sm, rec)
        ok, why = bulk.undo(self.sm, rec)
        self.assertTrue(ok, why)
        self.assertEqual(rec["drifted"], ["x"])
        self.assertIn("1 left alone", why)

    def test_a_second_undo_does_not_reset_the_records_count_of_what_it_restored(self):
        """record["restored"] went 1 -> 0, destroying the record's own log of what it put back."""
        _sm, rec = bulk.apply(self.sm, ["x", "y"], "black_box")
        self._reaffirm("x")
        bulk.undo(self.sm, rec)
        self.assertEqual(rec["restored"], 1)
        bulk.undo(self.sm, rec)
        self.assertEqual(rec["restored"], 1)

    def test_a_forced_retry_counts_only_the_moments_it_actually_changed(self):
        """The retry said "restored 3" for a pass that changed one moment, because it wrote the same
        prior values over the two it had already restored."""
        _sm, rec = bulk.apply(self.sm, ["x", "y", "z"], "black_box")
        self._reaffirm("x")
        bulk.undo(self.sm, rec)
        ok, why = bulk.undo(self.sm, rec, force=True)
        self.assertTrue(ok, why)
        self.assertIn("restored 1 moment(s)", why)
        self.assertEqual(rec["restored"], 3)

    def test_a_forced_retry_does_not_overwrite_a_decision_made_after_the_first_undo(self):
        """y was put back to pending by the first pass. Deciding it by hand and then granting the
        force must not write the bulk's stale prior value over that hand decision."""
        _sm, rec = bulk.apply(self.sm, ["x", "y"], "black_box")
        self._reaffirm("x")
        bulk.undo(self.sm, rec)
        y = [m for m in self.sm["moments"] if m["id"] == "y"][0]
        y["decision"], y["decision_source"] = "doesnt_count", "me"
        bulk.undo(self.sm, rec, force=True)
        self.assertEqual(self._pair("y"), ("doesnt_count", "me"))
        self.assertEqual(self._pair("x"), ("pending", None))

    def test_a_record_is_marked_undone_once_its_last_moment_has_been_put_back(self):
        """Never setting `undone` pinned the record at the head of undoable() for the whole session,
        which is what wedged the stack."""
        _sm, rec = bulk.apply(self.sm, ["x", "y"], "black_box")
        self._reaffirm("x")
        bulk.undo(self.sm, rec)
        self.assertFalse(rec["undone"])
        bulk.undo(self.sm, rec, force=True)
        self.assertTrue(rec["undone"])

    def test_the_second_undo_of_the_measured_episode_reports_one_drift_not_three_hundred(self):
        """The measured shape: 318 moments bulk-decided, one re-decided by hand afterwards. The
        second press said 318 "were decided again after the bulk" when 317 sat at pending."""
        sm = episode_with_318()
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED")
        _sm, rec = bulk.apply(sm, ids, "black_box")
        hand = sm["moments"][5]
        hand["decision"], hand["decision_source"] = "doesnt_count", "me"
        bulk.undo(sm, rec)
        self.assertEqual(rec["restored"], 317)
        ok, why = bulk.undo(sm, rec)
        self.assertTrue(ok, why)
        self.assertEqual(rec["drifted"], ["m005"])
        self.assertEqual(rec["restored"], 317)
        self.assertIn("restored 0 moment(s)", why)
        self.assertIn("1 left alone", why)


class DriftWedgeTests(unittest.TestCase):
    """One drifted moment used to make undo_last return ok=True while stepping back nothing, so the
    button reported success on every press and a drain loop ran forever.

    The answer is a refusal, not a skip. Dropping the drifted record out of the stack so an older one
    could be undone instead traded a useless press for silent data loss (see StackOrderTests), so these
    pin the refusal: the record stays at the head, says why, and names the force."""

    def setUp(self):
        self.sm = film(mom("a"), mom("b"), mom("c"))
        self.stack = bulk.new_stack()

    def _by_id(self, mid):
        return [m for m in self.sm["moments"] if m["id"] == mid][0]

    def _two_bulks_with_one_drifted(self):
        """An older bulk on c, then a newer one on a and b, with a decided again by hand."""
        _sm, r0 = bulk.apply(self.sm, ["c"], "blackout")
        bulk.push(self.stack, r0)
        _sm, r1 = bulk.apply(self.sm, ["a", "b"], "black_box")
        bulk.push(self.stack, r1)
        a = self._by_id("a")
        a["decision"], a["decision_source"] = "doesnt_count", "me"
        return r0, r1

    def test_a_record_held_back_by_drift_stays_at_the_head_instead_of_yielding_to_an_older_one(self):
        """Dropping it out of undoable() to hand back an older record is the regression: the older
        record then restores a value from before the newer action, which is still standing."""
        _r0, r1 = self._two_bulks_with_one_drifted()
        bulk.undo_last(self.sm, self.stack)
        self.assertIs(bulk.undoable(self.stack)[0], r1)
        self.assertEqual(bulk.depth(self.stack), 2)

    def test_an_earlier_bulk_is_reachable_only_once_the_later_one_has_been_dealt_with(self):
        """The skip on c is behind the drifted record, not in front of it. Handing it back while the
        newer record still holds a moment is what discarded the reviewer's own decisions."""
        r0, r1 = self._two_bulks_with_one_drifted()
        bulk.undo_last(self.sm, self.stack)
        ok, why = bulk.undo_last(self.sm, self.stack)
        self.assertFalse(ok, why)
        self.assertFalse(r0["undone"])
        self.assertEqual(self._by_id("c")["decision"], "blackout")
        # Forcing steps back the record that refused, and only then does the older one come up.
        self.assertTrue(bulk.undo_last(self.sm, self.stack, force=True)[0])
        self.assertTrue(r1["undone"])
        ok, why = bulk.undo_last(self.sm, self.stack)
        self.assertTrue(ok, why)
        self.assertTrue(r0["undone"])
        self.assertEqual(self._by_id("c")["decision"], "pending")

    def test_draining_the_stack_terminates_when_a_moment_drifted(self):
        """`while bulk.depth(stack): bulk.undo_last(sm, stack)` ran forever, ok=True every pass. The
        loop terminates on the refusal now, because walking PAST the refusal to an older record is the
        thing that loses work — the drain has to stop where the stack stops."""
        self._two_bulks_with_one_drifted()
        passes = 0
        for _ in range(20):
            if not bulk.depth(self.stack):
                break
            passes += 1
            ok, _why = bulk.undo_last(self.sm, self.stack)
            if not ok:
                break
        self.assertLess(passes, 20)
        self.assertEqual(self._by_id("b")["decision"], "pending")
        self.assertEqual(self._by_id("a")["decision"], "doesnt_count")

    def test_undo_last_refuses_in_words_when_only_drifted_records_are_left(self):
        """ok=True while restoring nothing is the answer that spun the button. The refusal has to
        name the force, because that is the only way past a drifted record."""
        self._two_bulks_with_one_drifted()
        bulk.undo_last(self.sm, self.stack)
        bulk.undo_last(self.sm, self.stack)
        ok, why = bulk.undo_last(self.sm, self.stack)
        self.assertFalse(ok)
        self.assertIn("force=True", why)

    def test_forcing_steps_back_the_drifted_record_itself_not_an_older_one(self):
        """Skipping past it would restore the older record's stale value over the newer action."""
        _r0, r1 = self._two_bulks_with_one_drifted()
        bulk.undo_last(self.sm, self.stack)
        ok, why = bulk.undo_last(self.sm, self.stack, force=True)
        self.assertTrue(ok, why)
        self.assertTrue(r1["undone"])
        self.assertEqual(self._by_id("a")["decision"], "pending")


class StackOrderTests(unittest.TestCase):
    """The stack is the ordering guarantee, and stepping OVER a record that refused breaks it.

    The regression these prevent was reproduced through the real HTTP handlers on 2026-09-24: two
    bulks over the same label, the reviewer then re-deciding that label from a card, and the second
    undo press silently discarding his decision by restoring the older record. It was worse than the
    wedge it replaced, because the wedge only refused."""

    def setUp(self):
        self.sm = film(mom("a"), mom("b"), mom("c"))
        self.stack = bulk.new_stack()

    def _pairs(self):
        return [(m["id"], m["decision"], m["decision_source"]) for m in self.sm["moments"]]

    def _by_id(self, mid):
        return [m for m in self.sm["moments"] if m["id"] == mid][0]

    def _two_overlapping_bulks_then_a_card_decision(self):
        """The reproduced session: blackout over the label, skip over the same label, then the card's
        label-scope decide, which dashboard/server.py writes as `bulk_rule` and pushes no record for.

        The moments then carry EXACTLY the pair the first bulk wrote, which is why the drift rule
        cannot see anything wrong with the first record."""
        _sm, older = bulk.apply(self.sm, ["a", "b", "c"], "blackout")
        bulk.push(self.stack, older)
        # `doesnt_count` where the reproduced session pressed `skip`: skip is refused since 2026-10-06
        # (it rendered nothing), and the stack mechanics under test do not depend on which it was.
        _sm, newer = bulk.apply(self.sm, ["a", "b", "c"], "doesnt_count")
        bulk.push(self.stack, newer)
        for m in self.sm["moments"]:
            m["decision"], m["decision_source"] = "blackout", "bulk_rule"
        return older, newer

    def test_the_second_undo_press_does_not_discard_a_decision_made_after_the_newer_bulk(self):
        """The regression verbatim: press 1 refused the newer record, press 2 was handed the OLDER one,
        found exactly the pair it had written, reported a clean "restored 3 moment(s)" and put all
        three moments back to pending. 318 decisions on one keypress on the measured episode."""
        older, newer = self._two_overlapping_bulks_then_a_card_decision()
        for press in range(3):
            ok, why = bulk.undo_last(self.sm, self.stack)
            self.assertFalse(ok, "press %d stepped something back: %s" % (press + 1, why))
            self.assertIn("decided again after the bulk", why)
        self.assertEqual(self._pairs(), [("a", "blackout", "bulk_rule"),
                                         ("b", "blackout", "bulk_rule"),
                                         ("c", "blackout", "bulk_rule")])
        self.assertFalse(older["undone"])
        self.assertFalse(newer["undone"])

    def test_the_undo_the_ui_offers_is_always_the_newest_outstanding_action(self):
        """server.py takes undoable(stack)[0] and undoes it with no force and no stack of its own, so
        position 0 is the whole ordering guarantee as far as the review screen is concerned."""
        older, newer = self._two_overlapping_bulks_then_a_card_decision()
        self.assertIs(bulk.undoable(self.stack)[0], newer)
        bulk.undo(self.sm, bulk.undoable(self.stack)[0])
        self.assertIs(bulk.undoable(self.stack)[0], newer)
        self.assertFalse(older["undone"])

    def test_the_measured_episode_is_not_reset_to_pending_by_one_press(self):
        """The same shape at the measured size: 318 moments, two bulks, then the label-scope decide.
        The press that "restored 318 moment(s)" was reporting data loss as a success."""
        sm = episode_with_318()
        ids = bulk.select(sm["moments"], label="FEMALE_BREAST_EXPOSED")
        stack = bulk.new_stack()
        bulk.push(stack, bulk.apply(sm, ids, "blackout")[1])
        bulk.push(stack, bulk.apply(sm, ids, "doesnt_count")[1])
        for m in sm["moments"]:
            m["decision"], m["decision_source"] = "blackout", "bulk_rule"
        bulk.undo_last(sm, stack)
        bulk.undo_last(sm, stack)
        self.assertEqual(sum(1 for m in sm["moments"] if m["decision"] == "blackout"), 318)

    def test_undoing_an_older_record_with_the_stack_refuses_the_moments_a_newer_record_holds(self):
        """A-B-A: the first record finds exactly the pair it wrote, so drift sees nothing. Only the
        stack knows the third action is still standing, and `undo` has to be given it."""
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["a"], "blackout")
        bulk.push(self.stack, r2)
        _sm, r3 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r3)
        ok, why = bulk.undo(self.sm, r1, stack=self.stack)
        self.assertTrue(ok, why)
        self.assertIn("restored 0 moment(s)", why)
        self.assertIn("a later bulk that has not been undone", why)
        self.assertEqual(r1["blocked"], ["a"])
        self.assertEqual(self._by_id("a")["decision"], "black_box")
        self.assertFalse(r1["undone"])
        self.assertFalse(r3["undone"])

    def test_forcing_does_not_step_an_older_record_over_a_newer_one_that_still_holds_the_moment(self):
        """force answers for drift — a newer DECISION the reviewer can be shown. A newer RECORD is not
        the same question: forcing past it would leave that record's own `before` describing a moment
        nobody was asked about."""
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["a"], "blackout")
        bulk.push(self.stack, r2)
        ok, why = bulk.undo(self.sm, r1, force=True, stack=self.stack)
        self.assertTrue(ok, why)
        self.assertIn("restored 0 moment(s)", why)
        self.assertEqual(self._by_id("a")["decision"], "blackout")
        self.assertFalse(r1["undone"])

    def test_a_blocked_record_is_still_undoable_once_the_newer_one_has_been_stepped_back(self):
        """A block is a wait, not a refusal forever. Marking the record undone on a blocked pass would
        drop it out of the stack having restored nothing at all."""
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        _sm, r2 = bulk.apply(self.sm, ["a"], "blackout")
        bulk.push(self.stack, r2)
        bulk.undo(self.sm, r1, stack=self.stack)
        self.assertTrue(bulk.undo_last(self.sm, self.stack)[0])
        self.assertTrue(r2["undone"])
        ok, why = bulk.undo(self.sm, r1, stack=self.stack)
        self.assertTrue(ok, why)
        self.assertIn("restored 1 moment(s)", why)
        self.assertEqual(self._by_id("a")["decision"], "pending")

    def test_a_record_that_only_ever_blocked_does_not_count_as_a_bulk_it_put_back(self):
        """`restored` is the record's log of what it actually wrote, and a blocked pass wrote nothing."""
        _sm, r1 = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, r1)
        _sm, _r2 = bulk.apply(self.sm, ["a"], "blackout")
        bulk.push(self.stack, _r2)
        bulk.undo(self.sm, r1, stack=self.stack)
        self.assertEqual(r1["restored"], 0)

    def test_undo_last_reports_a_refusal_rather_than_a_success_when_it_put_nothing_back(self):
        """ok=True while restoring nothing is what spun the undo button, and it is also what let a
        drain loop run forever."""
        _sm, rec = bulk.apply(self.sm, ["a"], "black_box")
        bulk.push(self.stack, rec)
        self._by_id("a")["decision"] = "doesnt_count"
        ok, why = bulk.undo_last(self.sm, self.stack)
        self.assertFalse(ok)
        self.assertIn("force=True", why)


class StickyDriftTests(unittest.TestCase):
    """A moment that drifted and was then put back to what the bulk wrote is undoable again.

    The regression (found 2026-09-24): `drifted` was judged from the stamp the last pass left, so the
    record disappeared from undoable() for good. depth() read 0 and the UI answered "nothing to undo"
    while the bulk's decision was still on the film — and only the unexposed bulk.undo(sm, record)
    could still reach it."""

    def setUp(self):
        self.sm = film(mom("a"), mom("b"), mom("c"), mom("d"))
        self.stack = bulk.new_stack()
        _sm, self.rec = bulk.apply(self.sm, ["a", "b", "c", "d"], "blackout")
        bulk.push(self.stack, self.rec)
        self._by_id("b")["decision"], self._by_id("b")["decision_source"] = "doesnt_count", "me"
        bulk.undo_last(self.sm, self.stack)

    def _by_id(self, mid):
        return [m for m in self.sm["moments"] if m["id"] == mid][0]

    def _reapply_what_the_bulk_wrote(self):
        """The reviewer changes his mind and puts b back to blackout by label scope, which
        dashboard/server.py writes as `bulk_rule` — exactly the pair the bulk wrote."""
        b = self._by_id("b")
        b["decision"], b["decision_source"] = "blackout", "bulk_rule"

    def test_the_depth_the_ui_shows_is_not_zero_while_the_bulks_decision_still_stands(self):
        """server.py publishes len(bulk.undoable(stack)) as undo_depth with no map to check against,
        so an answer of 0 here is the UI saying there is nothing to undo about a live bulk."""
        self.assertEqual(bulk.depth(self.stack), 1)
        self._reapply_what_the_bulk_wrote()
        self.assertEqual(bulk.depth(self.stack), 1)

    def test_a_drifted_moment_put_back_to_what_the_bulk_wrote_can_be_stepped_back_again(self):
        """Judged on the stamp, the record was spent; judged against the map, it has one moment left
        that it wrote and can legitimately put back."""
        self._reapply_what_the_bulk_wrote()
        self.assertIs(bulk.undoable(self.stack)[0], self.rec)
        ok, why = bulk.undo_last(self.sm, self.stack)
        self.assertTrue(ok, why)
        self.assertIn("restored 1 moment(s)", why)
        self.assertEqual((self._by_id("b")["decision"], self._by_id("b")["decision_source"]),
                         ("pending", None))
        self.assertTrue(self.rec["undone"])
        self.assertEqual(bulk.depth(self.stack), 0)

    def test_the_record_still_refuses_while_the_moment_really_has_drifted(self):
        """Un-sticking the stamp must not un-stick the rule: b still carries a hand decision here."""
        ok, why = bulk.undo_last(self.sm, self.stack)
        self.assertFalse(ok)
        self.assertIn("decided again after the bulk", why)
        self.assertEqual(self._by_id("b")["decision"], "doesnt_count")
        self.assertEqual(self.rec["restored"], 3)


class NoOpRecordTests(unittest.TestCase):
    """An apply that changed nothing must not look like an action that can be stepped back."""

    def setUp(self):
        self.sm = episode_with_318()
        self.ids = bulk.select(self.sm["moments"], label="FEMALE_BREAST_EXPOSED")

    def _apply(self):
        return bulk.apply(self.sm, self.ids, "black_box")[1]

    def test_an_apply_that_changed_nothing_is_not_counted_as_an_undoable_action(self):
        """depth() reported 2 where only one record could restore anything, and server.py publishes
        that number to the UI as undo_depth."""
        stack = bulk.new_stack()
        bulk.push(stack, self._apply())
        bulk.push(stack, self._apply())
        self.assertEqual(bulk.depth(stack), 1)

    def test_the_undo_press_after_a_double_clicked_apply_steps_back_the_real_bulk(self):
        """The press was spent on the no-op record: 'restored 0 moment(s)' while all 318 moments
        stayed black_box and the pass-2 gate stayed green."""
        stack = bulk.new_stack()
        bulk.push(stack, self._apply())
        bulk.push(stack, self._apply())
        ok, why = bulk.undo_last(self.sm, stack)
        self.assertTrue(ok, why)
        self.assertIn("restored 318 moment(s)", why)
        self.assertFalse(segmap.ready_for_pass2(self.sm)[0])

    def test_a_no_op_record_does_not_push_a_real_one_off_a_bounded_stack(self):
        """Measured: limit=2, one real 318-moment apply then two double-clicked no-ops, and all 318
        decisions became permanently un-undoable while two records that could restore nothing sat in
        the stack."""
        stack = bulk.new_stack(limit=2)
        bulk.push(stack, self._apply())
        bulk.push(stack, self._apply())
        bulk.push(stack, self._apply())
        self.assertEqual(stack["dropped"], 0)
        self.assertEqual(bulk.depth(stack), 1)
        ok, why = bulk.undo_last(self.sm, stack)
        self.assertTrue(ok, why)
        self.assertIn("restored 318 moment(s)", why)

    def test_a_bulk_refused_as_inert_leaves_nothing_to_undo_at_all(self):
        """The module's own case: `mute` over 318 nudity moments writes nothing, so its record can
        restore nothing and must not be offered as an undoable action."""
        stack = bulk.new_stack()
        bulk.push(stack, bulk.apply(self.sm, self.ids, "mute")[1])
        self.assertEqual(bulk.depth(stack), 0)
        self.assertEqual(bulk.undo_last(self.sm, stack), (False, "nothing to undo"))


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
