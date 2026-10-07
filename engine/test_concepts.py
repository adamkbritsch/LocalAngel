"""The concept policy. Most of these tests exist because the alternative behaviour would be
plausible-looking and wrong in a way nobody would notice from the output."""

import unittest

import concepts
import truth as truth_mod


class PolicyTests(unittest.TestCase):
    def test_nothing_here_can_be_auto_accepted(self):
        """The whole WSVAD family was rejected in Phase 0 because on hard-normal sets MGFN's
        false-alarm rate goes 3.3% to 30% and VadCLIP's 2.4% to 44.2%. Anything trained on this data
        inherits that risk, so every moment goes to review and none skips it."""
        shots = [(0, 1000)]
        for name in concepts.CONCEPTS:
            ms = concepts.moments_from_spans(name, [(100, 200)], shots, "G")
            self.assertTrue(ms)
            self.assertEqual(ms[0]["bucket"], "review")

    def test_gore_suggests_a_blackout_not_a_box(self):
        """On SA-Co/Gold the best open-vocab detector scores cgF1 24.6 against a human ceiling of
        72.8. A guessed rectangle over a wound is worse than an honest blackout."""
        self.assertFalse(concepts.CONCEPTS["gore"]["localises"])
        self.assertEqual(concepts.suggested_decision("gore", "PG"), "blackout")

    def test_a_concept_the_tier_ignores_suggests_doesnt_count(self):
        # fighting is severity 2: acted on at G, ignored at PG and PG-13.
        self.assertEqual(concepts.suggested_decision("fighting", "G"), "blackout")
        self.assertEqual(concepts.suggested_decision("fighting", "PG"), "doesnt_count")

    def test_tiers_mean_the_same_thing_as_they_do_for_nudity(self):
        import nudity_labels
        self.assertIs(concepts.nudity_labels.TIER_THRESHOLD, nudity_labels.TIER_THRESHOLD)

    def test_concepts_carry_no_boxes(self):
        ms = concepts.moments_from_spans("gore", [(100, 200)], [(0, 1000)], "G")
        self.assertEqual(ms[0]["coarse_boxes"], [])

    def test_an_unknown_concept_has_no_severity_and_masks_nowhere(self):
        self.assertEqual(concepts.severity("hovercraft"), 0)
        self.assertFalse(concepts.masked_at("hovercraft", "G"))


class SpanTests(unittest.TestCase):
    FRAMES = [0, 12, 24, 36, 48, 60, 72, 84]

    def test_a_single_frame_above_threshold_is_noise_not_a_span(self):
        scores = [0, 0, 0.9, 0, 0, 0, 0, 0]
        self.assertEqual(concepts.spans_above(self.FRAMES, scores, 0.5, stride=12), [])

    def test_two_consecutive_samples_make_a_span(self):
        scores = [0, 0, 0.9, 0.9, 0, 0, 0, 0]
        self.assertEqual(concepts.spans_above(self.FRAMES, scores, 0.5, stride=12), [(24, 48)])

    def test_a_short_gap_does_not_break_a_span(self):
        """Same reason the nudity tracker holds a box: the subject did not leave, the classifier
        wobbled."""
        scores = [0, 0.9, 0.9, 0.1, 0.9, 0.9, 0, 0]
        self.assertEqual(concepts.spans_above(self.FRAMES, scores, 0.5, stride=12), [(12, 72)])

    def test_a_long_gap_makes_two_spans(self):
        scores = [0.9, 0.9, 0, 0, 0, 0, 0.9, 0.9]
        out = concepts.spans_above(self.FRAMES, scores, 0.5, stride=12)
        self.assertEqual(out, [(0, 24), (72, 96)])

    def test_the_end_extends_one_stride_past_the_last_sample(self):
        """A sample speaks for the stride of frames it was drawn from; ending at the sample itself
        would leave stride-1 frames of a detected span unmasked."""
        scores = [0.9, 0.9, 0, 0, 0, 0, 0, 0]
        self.assertEqual(concepts.spans_above(self.FRAMES, scores, 0.5, stride=12)[0][1], 24)

    def test_rows_in_filename_order_give_the_same_spans_as_in_time_order(self):
        """Live-caught 2026-10-06. The embedding worker stores rows in FILENAME order — "0", "10008",
        "10020", ..., "12" — and pass1 handed that straight in. Runs were then built between rows
        that are neighbours in the file and minutes apart in the film, so every probe span in every
        scan was nonsense; clipping each span to its first shot had hidden how much."""
        frames = [0, 12, 24, 96, 108, 120, 132, 144, 156, 168, 180]
        scores = [0, 0.9, 0.9, 0, 0, 0, 0.9, 0.1, 0.9, 0.9, 0]
        lexical = sorted(range(len(frames)), key=lambda i: str(frames[i]))
        shuffled_f = [frames[i] for i in lexical]
        shuffled_s = [scores[i] for i in lexical]
        self.assertNotEqual(shuffled_f, frames, "the fixture must actually be out of order")
        self.assertEqual(concepts.spans_above(shuffled_f, shuffled_s, 0.5, stride=12),
                         concepts.spans_above(frames, scores, 0.5, stride=12))


class HysteresisTests(unittest.TestCase):
    """Drive (2011), 2026-10-07: the scene around a confident gore shot gets a lower bar, and nothing
    else does."""
    FRAMES = list(range(0, 12 * 40, 12))

    def _scores(self, hot):
        s = [0.0] * len(self.FRAMES)
        for i, v in hot.items():
            s[i] = v
        return s

    def test_a_weak_span_beside_a_confident_one_is_kept(self):
        s = self._scores({2: 0.5, 3: 0.5, 8: 0.05, 9: 0.05})
        out = concepts.spans_hysteresis(self.FRAMES, s, 0.1, 0.02, window_frames=120, stride=12)
        self.assertIn((96, 120), out)

    def test_a_weak_span_far_from_any_confident_one_is_dropped(self):
        s = self._scores({2: 0.5, 3: 0.5, 30: 0.05, 31: 0.05})
        out = concepts.spans_hysteresis(self.FRAMES, s, 0.1, 0.02, window_frames=120, stride=12)
        self.assertEqual(out, [(24, 48)])

    def test_no_confident_span_means_nothing_at_all(self):
        """Without a seed the lower bar never applies: a film of dim night driving stays quiet."""
        s = self._scores({8: 0.05, 9: 0.05})
        self.assertEqual(concepts.spans_hysteresis(self.FRAMES, s, 0.1, 0.02, 120, stride=12), [])

    def test_the_seed_itself_survives(self):
        s = self._scores({2: 0.5, 3: 0.5})
        self.assertEqual(concepts.spans_hysteresis(self.FRAMES, s, 0.1, 0.02, 0, stride=12),
                         concepts.spans_above(self.FRAMES, s, 0.1, stride=12))


class FusionTests(unittest.TestCase):
    def test_a_concept_needing_audio_keeps_only_the_agreed_part(self):
        """Intersection, not union. A union would make the queue larger than either detector alone,
        which is the opposite of what fusion is for."""
        out = concepts.fuse([(100, 300)], [(200, 400)], needs_audio=True)
        self.assertEqual(out, [(200, 300)])

    def test_no_audio_agreement_means_no_moment(self):
        self.assertEqual(concepts.fuse([(100, 200)], [(900, 1000)], needs_audio=True), [])

    def test_a_concept_not_needing_audio_passes_through(self):
        self.assertEqual(concepts.fuse([(100, 200)], [], needs_audio=False), [(100, 200)])

    def test_overlapping_agreements_merge_rather_than_duplicating(self):
        out = concepts.fuse([(100, 400)], [(150, 250), (240, 350)], needs_audio=True)
        self.assertEqual(out, [(150, 350)])

    def test_gore_does_not_need_audio_because_blood_is_visible_without_a_sound(self):
        self.assertFalse(concepts.CONCEPTS["gore"]["needs_audio"])
        self.assertTrue(concepts.CONCEPTS["fighting"]["needs_audio"])


class ShotConfinementTests(unittest.TestCase):
    def test_a_span_is_clipped_to_its_shot(self):
        """Keeps the invariant every other moment relies on: no moment crosses a segment boundary,
        because every segment boundary is a shot cut."""
        shots = [(0, 100), (100, 200), (200, 300)]
        ms = concepts.moments_from_spans("gore", [(50, 250)], shots, "G")
        self.assertEqual((ms[0]["start_frame"], ms[0]["end_frame"]), (50, 100))

    def test_a_span_across_cuts_becomes_one_moment_per_shot_and_loses_nothing(self):
        """Live-caught 2026-10-06 against whole-film truth: the span used to be clipped to the shot
        it STARTED in and the rest discarded. Gore is cut fast, so a probe span over a fight covers
        many shots — held-out frame recall was 70-80% while moment recall was 29-43%."""
        shots = [(0, 100), (100, 200), (200, 300)]
        ms = concepts.moments_from_spans("gore", [(50, 250)], shots, "G")
        self.assertEqual([(m["start_frame"], m["end_frame"], m["shot_id"]) for m in ms],
                         [(50, 100, 0), (100, 200, 1), (200, 250, 2)])

    def test_a_span_partly_outside_the_shots_keeps_the_covered_part(self):
        ms = concepts.moments_from_spans("gore", [(250, 400)], [(0, 100), (100, 300)], "G")
        self.assertEqual([(m["start_frame"], m["end_frame"]) for m in ms], [(250, 300)])

    def test_a_span_outside_every_shot_is_dropped(self):
        ms = concepts.moments_from_spans("gore", [(9000, 9100)], [(0, 100)], "G")
        self.assertEqual(ms, [])


class TrainingRowTests(unittest.TestCase):
    def _truth(self):
        t = truth_mod.new_truth("f", "a.mkv", "24/1", 10000)
        truth_mod.add_examined(t, 0, 1000)
        t["regions"] = [
            truth_mod.new_region("g1", "violence", 100, 200, "gore"),
            truth_mod.new_region("f1", "violence", 400, 500, "fighting"),
        ]
        return t

    FRAMES = [0, 120, 150, 420, 450, 600, 5000]

    def test_frames_inside_the_concepts_own_regions_are_positive(self):
        idx, y = concepts.training_rows(self._truth(), self.FRAMES, "gore")
        pos = [self.FRAMES[i] for i, label in zip(idx, y) if label == 1.0]
        self.assertEqual(pos, [120, 150])

    def test_frames_in_a_DIFFERENT_concept_of_the_same_category_are_neither(self):
        """A fighting frame is not a gore positive, and it is not a safe gore negative either — so it
        is left out rather than guessed at."""
        idx, y = concepts.training_rows(self._truth(), self.FRAMES, "gore")
        used = {self.FRAMES[i] for i in idx}
        self.assertNotIn(420, used)
        self.assertNotIn(450, used)

    def test_examined_frames_outside_every_region_are_negative(self):
        idx, y = concepts.training_rows(self._truth(), self.FRAMES, "gore")
        neg = [self.FRAMES[i] for i, label in zip(idx, y) if label == 0.0]
        self.assertIn(0, neg)
        self.assertIn(600, neg)

    def test_an_unexamined_frame_is_not_a_negative(self):
        """Training on it as one teaches the probe that whatever it contains is fine — the single
        most expensive mistake available here."""
        idx, _y = concepts.training_rows(self._truth(), self.FRAMES, "gore")
        self.assertNotIn(6, idx)          # frame 5000, outside the examined span

    def test_an_unlabelled_region_counts_for_its_category(self):
        t = self._truth()
        t["regions"].append(truth_mod.new_region("u1", "violence", 700, 800, None))
        idx, y = concepts.training_rows(t, [750], "gore")
        self.assertEqual(y, [1.0])

    def test_a_file_examined_for_another_category_vouches_for_nothing_here(self):
        """Drive (2011), 2026-10-07: a nudity-only truth file would otherwise hand every frame of a
        violent film to the gore probe as a certain negative."""
        t = self._truth()
        t["examined_categories"] = ["nudity"]
        self.assertEqual(concepts.training_rows(t, self.FRAMES, "gore"), ([], []))
        t["examined_categories"] = ["nudity", "violence"]
        idx, _y = concepts.training_rows(t, self.FRAMES, "gore")
        self.assertTrue(idx)


class UncertaintyTests(unittest.TestCase):
    def test_the_least_certain_frame_comes_first(self):
        """Replaces zero-shot prompt ranking, and asks a better question: the most informative frame
        is the one the current probe cannot call."""
        order = concepts.uncertainty_order([0.99, 0.51, 0.02, 0.60])
        self.assertEqual(order[0], 1)
        self.assertEqual(order[-1], 0)

    def test_an_empty_score_list_is_an_empty_order(self):
        self.assertEqual(concepts.uncertainty_order([]), [])


class HeadPathTests(unittest.TestCase):
    def test_a_head_is_keyed_by_embedder_revision(self):
        """Apple ships revisions 1 and 2. A head trained in one embedding space scoring vectors from
        another is nonsense that produces confident numbers."""
        a = concepts.head_path("/h", "gore", 1)
        b = concepts.head_path("/h", "gore", 2)
        self.assertNotEqual(a, b)
        self.assertIn("r2", b)


if __name__ == "__main__":
    unittest.main()
