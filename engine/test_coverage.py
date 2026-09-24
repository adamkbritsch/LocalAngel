"""Tests for coverage.py — the strip that is the only instrument able to surface a MISS.

Two concerns carry most of the weight here. The bin arithmetic must round-trip exactly, because a
one-column error silently misaligns the strip against the proxy the user is scrubbing and the
instrument starts lying instead of reporting. And absence must survive every path: an empty bin, a
head gap, a tail gap and a film with no moments at all are the findings, not the missing results.

Fixture numbers are this project's own: 165,434 frames is ~115 minutes at 24000/1001, the feature
length truth.py quotes, and 1080 bins is the app window's width in points."""

import unittest

import coverage
import segmap
import timing

RATE = "24000/1001"
TOTAL = 165434                      # ~115 min at 24000/1001


def at(minutes, rate=RATE):
    """The frame `minutes` into the film, exactly."""
    return timing.seconds_to_frames(minutes * 60.0, rate)


def film(total_frames=TOTAL, rate=RATE, duration_s=None, moments=None):
    """A segment map with a known length. duration_s stays unset unless a test wants the fallback."""
    sm = segmap.new_map("fp0", "film.mkv", duration_s or 0.0, rate, 3840, 2160)
    sm["media"]["duration_s"] = duration_s
    sm["media"]["total_frames"] = total_frames
    sm["moments"] = list(moments or [])
    return sm


def mom(mid, a, b, category="nudity", label="FEMALE_BREAST_EXPOSED", severity=4,
        decision="pending"):
    m = segmap.new_moment(mid, category, label, a, b, 0, severity=severity)
    m["decision"] = decision
    if decision != "pending":
        m["decision_source"] = "me"
    return m


class BinArithmeticTests(unittest.TestCase):
    """The round trip. Everything the strip claims about where a column points rests on this."""

    SMALL = ((10, 3), (3, 10), (1, 1), (1, 2), (2, 1), (100, 7), (7, 100), (1000, 10), (99, 99))

    def test_every_frame_lands_in_the_bin_that_claims_it(self):
        """The whole contract in one assertion: a frame's bin must be a bin whose own range
        contains that frame. A mismatch is a strip that seeks to the wrong shot."""
        for total, bins in self.SMALL:
            for frame in range(total):
                i = coverage.bin_for_frame(frame, total, bins)
                self.assertIsNotNone(i, (total, bins, frame))
                a, b = coverage.frames_for_bin(i, total, bins)
                self.assertTrue(a <= frame < b, (total, bins, frame, i, a, b))

    def test_the_round_trip_holds_at_feature_length(self):
        """1080 columns over 165,434 frames is the real case; every column boundary is a place an
        off-by-one would hide."""
        for i in range(1080):
            a, b = coverage.frames_for_bin(i, TOTAL, 1080)
            self.assertEqual(coverage.bin_for_frame(a, TOTAL, 1080), i)
            self.assertEqual(coverage.bin_for_frame(b - 1, TOTAL, 1080), i)
        for frame in range(0, TOTAL, 97):
            i = coverage.bin_for_frame(frame, TOTAL, 1080)
            a, b = coverage.frames_for_bin(i, TOTAL, 1080)
            self.assertTrue(a <= frame < b, (frame, i, a, b))

    def test_the_bins_partition_the_film_with_no_frame_in_two_columns(self):
        """Overlapping columns would double-count a moment and leave a real gap undrawn."""
        for total, bins in self.SMALL:
            covered = 0
            previous_end = 0
            for i in range(bins):
                a, b = coverage.frames_for_bin(i, total, bins)
                self.assertEqual(a, previous_end, (total, bins, i))
                previous_end = b
                covered += b - a
            self.assertEqual(previous_end, total, (total, bins))
            self.assertEqual(covered, total, (total, bins))

    def test_the_naive_mirror_formula_is_exactly_the_bug_this_guards(self):
        """frame * bins // total is the obvious inverse and it is wrong: at 10 frames in 3 columns
        it puts frame 3 in column 0 while the partition puts it in column 1."""
        self.assertEqual(coverage.frames_for_bin(1, 10, 3), (3, 6))
        self.assertEqual(coverage.bin_for_frame(3, 10, 3), 1)
        self.assertEqual(3 * 3 // 10, 0)

    def test_a_frame_outside_the_film_has_no_column_rather_than_the_nearest_one(self):
        """Clamping here would paint the last column for a stretch of film that does not exist."""
        self.assertIsNone(coverage.bin_for_frame(1000, 1000, 10))
        self.assertIsNone(coverage.bin_for_frame(-1, 1000, 10))

    def test_a_film_of_no_length_has_no_columns(self):
        self.assertIsNone(coverage.bin_for_frame(0, 0, 10))
        self.assertEqual(coverage.frames_for_bin(0, 0, 10), (0, 0))

    def test_zero_or_negative_bins_are_refused_rather_than_dividing_by_zero(self):
        self.assertIsNone(coverage.bin_for_frame(5, 1000, 0))
        self.assertIsNone(coverage.bin_for_frame(5, 1000, -4))
        self.assertEqual(coverage.frames_for_bin(0, 1000, 0), (0, 0))

    def test_a_column_index_outside_the_strip_is_not_a_frame_range(self):
        self.assertEqual(coverage.frames_for_bin(10, 1000, 10), (0, 0))
        self.assertEqual(coverage.frames_for_bin(-1, 1000, 10), (0, 0))

    def test_more_columns_than_frames_leaves_empty_ranges_rather_than_overlapping_ones(self):
        """A 10-column strip over a 3-frame clip: seven columns cover nothing, and that must not be
        expressed by giving two columns the same frame."""
        widths = [coverage.frames_for_bin(i, 3, 10) for i in range(10)]
        self.assertEqual([b - a for a, b in widths], [0, 0, 0, 1, 0, 0, 1, 0, 0, 1])
        self.assertEqual(sum(b - a for a, b in widths), 3)

    def test_the_arithmetic_stays_integer_at_a_scale_where_a_float_would_drift(self):
        """A billion frames is far past any real film, and that is the point: if a float crept in,
        the round trip is where it would show, not in a 1000-frame fixture."""
        total, bins = 10 ** 9, 1080
        for i in (0, 1, 539, 540, 1079):
            a, b = coverage.frames_for_bin(i, total, bins)
            self.assertIsInstance(a, int)
            self.assertIsInstance(b, int)
            self.assertEqual(coverage.bin_for_frame(a, total, bins), i)
            self.assertEqual(coverage.bin_for_frame(b - 1, total, bins), i)

    def test_a_range_ending_on_a_column_boundary_does_not_smear_into_the_next_column(self):
        """bin_range asks for end_frame - 1. Asking for end_frame would mark one column too many and
        show coverage the film does not have."""
        self.assertEqual(coverage.bin_range(100, 200, 1000, 10), (1, 1))
        self.assertEqual(coverage.bin_range(100, 201, 1000, 10), (1, 2))

    def test_an_empty_range_has_no_columns(self):
        self.assertIsNone(coverage.bin_range(100, 100, 1000, 10))
        self.assertIsNone(coverage.bin_range(200, 100, 1000, 10))


class TotalFramesTests(unittest.TestCase):
    def test_the_recorded_total_is_preferred(self):
        self.assertEqual(coverage.total_frames_of(film(total_frames=1234)), 1234)

    def test_it_falls_back_to_the_duration_and_the_rate(self):
        """A map written before total_frames was filled in still has a probed duration, and a strip
        is better than no strip."""
        sm = film(total_frames=None, duration_s=6900.0)
        self.assertEqual(coverage.total_frames_of(sm),
                         timing.seconds_to_frames(6900.0, RATE))

    def test_it_never_derives_the_length_from_the_last_moment(self):
        """The tempting third fallback, and the one that would delete the tail gap: a film whose
        only moment is at 40 minutes would become 40 minutes long."""
        sm = film(total_frames=None, duration_s=None,
                  moments=[mom("m1", at(40), at(40) + 240)])
        self.assertEqual(coverage.total_frames_of(sm), 0)

    def test_an_unknown_length_is_zero_rather_than_a_guess(self):
        self.assertEqual(coverage.total_frames_of(film(total_frames=None, duration_s=None)), 0)


class MomentSpanTests(unittest.TestCase):
    def test_an_inverted_moment_is_clamped_to_one_frame_and_not_dropped(self):
        """end_frame is the derived bound, so it is the likelier corruption. Dropping the moment
        would leave the strip reporting its stretch as unflagged, which reads as 'nothing here'."""
        self.assertEqual(coverage.moment_span(mom("m1", 500, 100), 1000), (500, 501))

    def test_a_moment_running_past_the_end_is_clamped_to_the_end(self):
        self.assertEqual(coverage.moment_span(mom("m1", 900, 1200), 1000), (900, 1000))

    def test_a_negative_start_is_clamped_to_frame_zero(self):
        self.assertEqual(coverage.moment_span(mom("m1", -50, 100), 1000), (0, 100))

    def test_a_moment_entirely_past_the_end_has_no_span_at_all(self):
        """There is no column for it, and stretching the last column to hold it would claim
        coverage over real frames that were never flagged."""
        self.assertIsNone(coverage.moment_span(mom("m1", 1200, 1300), 1000))

    def test_a_moment_entirely_before_the_film_has_no_span(self):
        self.assertIsNone(coverage.moment_span(mom("m1", -300, -100), 1000))

    def test_a_film_of_no_length_has_no_spans(self):
        self.assertIsNone(coverage.moment_span(mom("m1", 0, 100), 0))

    def test_a_moment_with_no_start_frame_has_no_span_rather_than_one_at_frame_zero(self):
        """`int(m.get("start_frame") or 0)` read a missing or null key as frame 0, which painted the
        strip from the head of the film — the only silent path in this module that ADDED coverage."""
        missing = mom("m1", 0, 500)
        del missing["start_frame"]
        self.assertIsNone(coverage.moment_span(missing, 1000))
        null = mom("m2", 0, 500)
        null["start_frame"] = None
        self.assertIsNone(coverage.moment_span(null, 1000))

    def test_a_moment_with_no_end_frame_is_still_drawn_at_its_start(self):
        """The start frame is the one a detector actually fired on, so a map missing only the derived
        bound keeps its single frame rather than vanishing from the strip."""
        m = mom("m1", 400, 500)
        m["end_frame"] = None
        self.assertEqual(coverage.moment_span(m, 1000), (400, 401))


class FlaggedSpanTests(unittest.TestCase):
    def test_overlapping_moments_merge_into_one_span(self):
        """Shot propagation gives two subjects in one shot the same frames. Counting those frames
        twice is how a covered fraction gets above 1.0."""
        sm = film(total_frames=1000, moments=[mom("m1", 100, 300), mom("m2", 150, 250)])
        self.assertEqual(coverage.flagged_spans(sm), [(100, 300)])

    def test_touching_moments_merge_with_no_one_frame_hole_between_them(self):
        sm = film(total_frames=1000, moments=[mom("m1", 100, 200), mom("m2", 200, 300)])
        self.assertEqual(coverage.flagged_spans(sm), [(100, 300)])

    def test_separate_moments_stay_separate(self):
        sm = film(total_frames=1000, moments=[mom("m1", 100, 200), mom("m2", 400, 500)])
        self.assertEqual(coverage.flagged_spans(sm), [(100, 200), (400, 500)])

    def test_moments_arrive_in_any_order_and_come_back_sorted(self):
        sm = film(total_frames=1000, moments=[mom("m2", 400, 500), mom("m1", 100, 200)])
        self.assertEqual(coverage.flagged_spans(sm), [(100, 200), (400, 500)])


class StripShapeTests(unittest.TestCase):
    def test_a_moment_marks_every_column_it_spans_not_just_its_first(self):
        """A 90-second moment covers fourteen columns of the real strip. Marking only the first
        would draw thirteen columns of flagged film as unflagged — a false gap."""
        sm = film(total_frames=1000, moments=[mom("m1", 150, 460)])
        rows = coverage.strip(sm, 10)
        marked = [r["index"] for r in rows if not r["empty"]]
        self.assertEqual(marked, [1, 2, 3, 4])

    def test_a_column_with_no_moment_is_explicitly_empty(self):
        """`empty` is stored rather than inferred, so a future field cannot make a bin look
        occupied and so the draw loop never has to recompute absence."""
        rows = coverage.strip(film(total_frames=1000, moments=[mom("m1", 150, 200)]), 10)
        self.assertTrue(rows[0]["empty"])
        self.assertEqual(rows[0]["categories"], [])
        self.assertEqual(rows[0]["max_severity"], 0)
        self.assertEqual(rows[0]["total"], 0)
        self.assertFalse(rows[1]["empty"])

    def test_a_film_with_no_moments_is_a_strip_of_entirely_empty_columns(self):
        """The findable-by-eye case: every column empty is a legible statement, and it is the one
        the review screen exists to make visible."""
        rows = coverage.strip(film(total_frames=1000), 10)
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(r["empty"] for r in rows))
        self.assertTrue(all(r["frames"] == 100 for r in rows))

    def test_each_column_carries_the_frames_it_covers(self):
        rows = coverage.strip(film(total_frames=1000), 10)
        self.assertEqual((rows[0]["start_frame"], rows[0]["end_frame"]), (0, 100))
        self.assertEqual((rows[9]["start_frame"], rows[9]["end_frame"]), (900, 1000))

    def test_an_unknown_film_length_yields_no_strip_rather_than_an_empty_one(self):
        """A uniformly empty strip reads as 'nothing was found in this film' — the single statement
        this instrument must never make wrongly."""
        self.assertEqual(coverage.strip(film(total_frames=None, duration_s=None)), [])

    def test_zero_or_negative_columns_yield_no_strip(self):
        self.assertEqual(coverage.strip(film(total_frames=1000), 0), [])
        self.assertEqual(coverage.strip(film(total_frames=1000), -10), [])

    def test_more_columns_than_frames_keeps_the_frameless_columns_distinguishable(self):
        """bins > total_frames happens on a short test clip. A column covering no frames is not a
        gap in the film, so the UI has to be able to tell it apart from one that is."""
        sm = film(total_frames=3, moments=[mom("m1", 0, 3)])
        rows = coverage.strip(sm, 10)
        self.assertEqual([r["frames"] for r in rows], [0, 0, 0, 1, 0, 0, 1, 0, 0, 1])
        self.assertEqual(sum(r["frames"] for r in rows), 3)
        self.assertTrue(all(r["empty"] for r in rows[:3]))
        self.assertTrue(all(not r["empty"] for r in rows[3:]),
                        "a fully flagged film must not be drawn with holes in it")


class StripContentTests(unittest.TestCase):
    def test_max_severity_is_the_worst_moment_in_the_column(self):
        """The strip's brightness is severity. Averaging would let a severity-5 finding disappear
        behind three mild ones in the same column.

        The WORST moment is listed first on purpose. With it listed last this test passed under
        plain last-wins assignment too — `row["max_severity"] = severity` left all 81 tests green
        (measured 2026-09-23), while a column holding a severity-5 finding followed by a milder one
        drew dim and read as mild."""
        sm = film(total_frames=1000, moments=[mom("m1", 100, 150, severity=5),
                                              mom("m2", 120, 180, severity=2)])
        rows = coverage.strip(sm, 10)
        self.assertEqual(rows[1]["max_severity"], 5)
        self.assertEqual(coverage.text_strip(rows), ".5........")

    def test_decided_and_pending_are_counted_separately(self):
        """The review screen needs 'work left here' per column, not just 'something here'."""
        sm = film(total_frames=1000, moments=[mom("m1", 100, 150, decision="black_box"),
                                              mom("m2", 120, 180)])
        rows = coverage.strip(sm, 10)
        self.assertEqual((rows[1]["decided"], rows[1]["pending"]), (1, 1))

    def test_a_missing_decision_key_counts_as_pending(self):
        """A hand-written or migrated map can lack the key. Counting it as decided would hide
        undecided work, which is the direction that ships an unreviewed film."""
        m = mom("m1", 100, 150)
        del m["decision"]
        rows = coverage.strip(film(total_frames=1000, moments=[m]), 10)
        self.assertEqual((rows[1]["decided"], rows[1]["pending"]), (0, 1))

    def test_categories_are_listed_once_each_in_segmap_order(self):
        """Alphabetical order would reshuffle the legend the first time a new category appeared and
        read as the strip having changed."""
        sm = film(total_frames=1000, moments=[
            mom("m1", 100, 150, category="language", label="profanity", severity=2),
            mom("m2", 110, 160),
            mom("m3", 120, 170)])
        rows = coverage.strip(sm, 10)
        self.assertEqual(rows[1]["categories"], ["nudity", "language"])

    def test_a_moment_is_counted_in_every_column_it_touches(self):
        """The counts answer 'what is here', so they deliberately do not partition the film: summed
        across the strip they exceed len(moments)."""
        sm = film(total_frames=1000, moments=[mom("m1", 0, 1000)])
        rows = coverage.strip(sm, 10)
        self.assertEqual([r["total"] for r in rows], [1] * 10)
        self.assertEqual(sum(r["total"] for r in rows), 10)

    def test_two_moments_over_the_same_frames_are_both_counted(self):
        """Two subjects in one shot are two review cards, and the column has to say so."""
        sm = film(total_frames=1000, moments=[mom("m1", 100, 200), mom("m2", 100, 200)])
        rows = coverage.strip(sm, 10)
        self.assertEqual(rows[1]["total"], 2)
        self.assertEqual(rows[1]["ids"], ["m1", "m2"])

    def test_an_inverted_moment_still_marks_the_strip(self):
        """Clamped to one frame rather than dropped: a dropped moment leaves its stretch reading as
        unflagged, and unflagged is what a reviewer reads as 'nothing here'."""
        rows = coverage.strip(film(total_frames=1000, moments=[mom("m1", 500, 100)]), 10)
        self.assertEqual([r["index"] for r in rows if not r["empty"]], [5])

    def test_a_moment_past_the_end_is_not_clamped_onto_the_last_column(self):
        """Painting it on the last column would claim coverage over real frames nothing flagged."""
        rows = coverage.strip(film(total_frames=1000, moments=[mom("m1", 1200, 1300)]), 10)
        self.assertTrue(all(r["empty"] for r in rows))

    def test_a_moment_with_no_start_frame_fabricates_no_coverage_at_the_head_of_the_film(self):
        """A null start used to mark the first five columns, DELETE the head gap from gaps() and put
        covered_fraction at 0.5 — and the head is one of the two places a real miss likeliest hides.
        """
        m = mom("m1", 0, 500)
        m["start_frame"] = None
        sm = film(total_frames=1000, moments=[m])
        self.assertTrue(all(r["empty"] for r in coverage.strip(sm, 10)))
        self.assertEqual([(g["start_frame"], g["end_frame"])
                          for g in coverage.gaps(sm, "24/1", 0.0)], [(0, 1000)])
        self.assertEqual(coverage.density(sm, "24/1")["covered_fraction"], 0.0)


class GapTests(unittest.TestCase):
    def test_the_head_of_the_film_is_a_gap(self):
        """A film whose first flagged moment is at 40 minutes has a 40-minute gap. A pairwise scan
        between moments produces no head gap at all, and the opening act is one of the two places a
        detector has least been checked."""
        sm = film(moments=[mom("m1", at(40), at(40) + 240)])
        found = coverage.gaps(sm, RATE, min_seconds=60.0)
        head = [g for g in found if g["start_frame"] == 0]
        self.assertEqual(len(head), 1)
        self.assertEqual(head[0]["end_frame"], at(40))
        self.assertTrue(2300 < head[0]["seconds"] < 2450, head[0]["seconds"])

    def test_the_tail_of_the_film_is_a_gap(self):
        """The other end of the same bug: a pairwise scan stops at the last moment."""
        sm = film(moments=[mom("m1", at(10), at(10) + 240)])
        found = coverage.gaps(sm, RATE, min_seconds=60.0)
        tail = [g for g in found if g["end_frame"] == TOTAL]
        self.assertEqual(len(tail), 1)
        self.assertEqual(tail[0]["start_frame"], at(10) + 240)

    def test_a_film_with_no_moments_is_one_gap_over_the_whole_runtime(self):
        """A finding, not an empty result. It means either the film is clean or Pass 1 found
        nothing, and only scrubbing can tell those apart."""
        found = coverage.gaps(film(), RATE, min_seconds=60.0)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["start_frame"], found[0]["end_frame"]), (0, TOTAL))

    def test_a_film_shorter_than_the_reporting_floor_still_reports_its_whole_film_gap(self):
        """The 60 s floor was applied to the whole-film gap too, so a 400-frame clip with nothing
        flagged reported NO unflagged stretches while density called the whole film one gap."""
        sm = film(total_frames=400, moments=[])
        found = coverage.gaps(sm, RATE)
        self.assertEqual([(g["start_frame"], g["end_frame"]) for g in found], [(0, 400)])
        self.assertLess(found[0]["seconds"], 60.0)

    def test_the_whole_film_gap_survives_the_floor_in_the_shape_the_dashboard_calls_it(self):
        """server.py passes a float fps and takes the default floor, and the app hides the gap row
        entirely on an empty list, so the module's loudest finding was invisible on short clips."""
        sm = film(total_frames=400, moments=[])
        found = coverage.gaps(sm, 24000.0 / 1001.0)
        self.assertEqual([(g["start_frame"], g["end_frame"]) for g in found], [(0, 400)])

    def test_the_floor_still_filters_an_ordinary_short_gap_on_a_short_film(self):
        """The exemption covers the whole-film gap only. Widening it to 'never filter a short film'
        would put the ordinary spacing between moments back in the list, which points nowhere."""
        sm = film(total_frames=400, moments=[mom("m1", 100, 110)])
        self.assertEqual(coverage.gaps(sm, RATE), [])

    def test_gaps_are_ranked_longest_first(self):
        """Review time is the scarce resource; the top of the list is where an hour of scrubbing
        buys the most."""
        sm = film(total_frames=10000, moments=[mom("m1", 500, 600), mom("m2", 5000, 5100)])
        found = coverage.gaps(sm, "24/1", min_seconds=0.0)
        self.assertEqual([g["frames"] for g in found], [4900, 4400, 500])
        self.assertEqual([g["start_frame"] for g in found], [5100, 600, 0])

    def test_equal_gaps_are_ordered_by_position_so_the_list_is_deterministic(self):
        """An unstable order would reshuffle the panel between two identical renders."""
        sm = film(total_frames=1000, moments=[mom("m1", 400, 600)])
        found = coverage.gaps(sm, "24/1", min_seconds=0.0)
        self.assertEqual([g["start_frame"] for g in found], [0, 600])

    def test_overlapping_moments_do_not_invent_a_gap_between_them(self):
        """Raw pairwise spans on shot-propagated moments produce negative-length holes; merging
        first is what keeps them out of the list."""
        sm = film(total_frames=1000, moments=[mom("m1", 100, 500), mom("m2", 200, 300)])
        found = coverage.gaps(sm, "24/1", min_seconds=0.0)
        self.assertEqual([(g["start_frame"], g["end_frame"]) for g in found],
                         [(500, 1000), (0, 100)])

    def test_adjacent_moments_leave_no_zero_length_gap(self):
        sm = film(total_frames=1000, moments=[mom("m1", 0, 500), mom("m2", 500, 1000)])
        self.assertEqual(coverage.gaps(sm, "24/1", min_seconds=0.0), [])

    def test_a_fully_flagged_film_has_no_gaps(self):
        sm = film(total_frames=1000, moments=[mom("m1", 0, 1000)])
        self.assertEqual(coverage.gaps(sm, "24/1", min_seconds=0.0), [])

    def test_short_gaps_are_filtered_out_by_min_seconds(self):
        """Without the floor the list is dominated by the ordinary spacing between moments and
        stops pointing anywhere."""
        sm = film(total_frames=10000, moments=[mom("m1", 100, 200), mom("m2", 300, 400)])
        found = coverage.gaps(sm, "24/1", min_seconds=60.0)
        self.assertEqual([(g["start_frame"], g["end_frame"]) for g in found], [(400, 10000)])

    def test_seconds_come_from_the_exact_rational_rate(self):
        sm = film(total_frames=48000, moments=[])
        found = coverage.gaps(sm, RATE, min_seconds=0.0)
        self.assertAlmostEqual(found[0]["seconds"],
                               timing.frames_to_seconds(48000, RATE), places=3)

    def test_the_rate_defaults_to_the_map_s_own(self):
        found = coverage.gaps(film(total_frames=48000), min_seconds=0.0)
        self.assertAlmostEqual(found[0]["seconds"],
                               timing.frames_to_seconds(48000, RATE), places=3)

    def test_an_unusable_rate_reports_the_gaps_undated_rather_than_reporting_none(self):
        """An empty list would read as 'no gaps', which is the exact failure this module exists to
        prevent. Stretches without durations are still stretches."""
        sm = film(total_frames=1000, rate="0/0", moments=[mom("m1", 400, 600)])
        found = coverage.gaps(sm, None, min_seconds=60.0)
        self.assertEqual([(g["start_frame"], g["end_frame"]) for g in found],
                         [(0, 400), (600, 1000)])
        self.assertTrue(all(g["seconds"] is None for g in found))

    def test_an_unknown_film_length_yields_no_gaps(self):
        """With no runtime there is nothing to have a gap in, and inventing one from the last
        moment would hide the tail gap permanently."""
        self.assertEqual(coverage.gaps(film(total_frames=None, duration_s=None), RATE), [])

    def test_a_moment_past_the_end_does_not_swallow_the_tail_gap(self):
        sm = film(total_frames=1000, moments=[mom("m1", 5000, 6000)])
        found = coverage.gaps(sm, "24/1", min_seconds=0.0)
        self.assertEqual([(g["start_frame"], g["end_frame"]) for g in found], [(0, 1000)])


class DensityTests(unittest.TestCase):
    def test_moments_per_hour_is_measured_against_the_runtime(self):
        """Per hour of FILM, not per hour of flagged film — the second is a ratio of the detector to
        itself and always looks busy."""
        hour = timing.seconds_to_frames(3600.0, RATE)
        moments = [mom("m%d" % i, 1000 * i, 1000 * i + 100) for i in range(12)]
        got = coverage.density(film(total_frames=hour, moments=moments), RATE)
        self.assertAlmostEqual(got["moments_per_hour"], 12.0, places=1)

    def test_undecided_counts_pending_moments_only(self):
        sm = film(total_frames=1000, moments=[mom("m1", 0, 100, decision="black_box"),
                                              mom("m2", 200, 300),
                                              mom("m3", 400, 500)])
        self.assertEqual(coverage.density(sm, RATE)["undecided"], 2)

    def test_the_covered_fraction_does_not_double_count_overlapping_moments(self):
        """Two subjects in one shot are two moments over the same 100 frames. Summed raw, a busy
        film reports more than 100% coverage and the panel stops being believed."""
        sm = film(total_frames=1000, moments=[mom("m1", 100, 200), mom("m2", 100, 200),
                                              mom("m3", 150, 180)])
        got = coverage.density(sm, "24/1")
        self.assertEqual(got["covered_frames"], 100)
        self.assertEqual(got["covered_fraction"], 0.1)

    def test_a_film_with_no_moments_reports_zero_coverage_and_one_whole_film_gap(self):
        got = coverage.density(film(total_frames=1000), "24/1")
        self.assertEqual(got["covered_frames"], 0)
        self.assertEqual(got["covered_fraction"], 0.0)
        self.assertEqual(got["largest_gap_frames"], 1000)

    def test_the_largest_gap_ignores_the_reporting_floor(self):
        """density must describe the film, not the filtered list: a film whose largest gap is under
        min_seconds still has one."""
        sm = film(total_frames=1000, moments=[mom("m1", 0, 400), mom("m2", 500, 1000)])
        self.assertEqual(coverage.density(sm, "24/1")["largest_gap_frames"], 100)

    def test_a_fully_covered_film_reports_a_zero_gap_and_an_unmeasurable_one_reports_None(self):
        """Zero is a measurement and None is the absence of one. Collapsing them would let "this
        film has no unflagged stretch" and "this film's length is unknown" print the same."""
        full = film(total_frames=1000, moments=[mom("m1", 0, 1000)])
        self.assertEqual(coverage.density(full, "24/1")["largest_gap_frames"], 0)
        self.assertEqual(coverage.density(full, "24/1")["largest_gap_seconds"], 0.0)
        blank = film(total_frames=None, duration_s=None, moments=[mom("m1", 0, 100)])
        self.assertIsNone(coverage.density(blank, "24/1")["largest_gap_frames"])
        self.assertIsNone(coverage.density(blank, "24/1")["largest_gap_seconds"])

    def test_an_unknown_length_reports_None_rather_than_zero(self):
        """A plausible zero next to a real number gets believed. truth.py's rule: nothing to
        measure scores nothing, not zero."""
        got = coverage.density(film(total_frames=None, duration_s=None,
                                    moments=[mom("m1", 0, 100)]), RATE)
        self.assertEqual(got["moments"], 1)
        self.assertIsNone(got["runtime_seconds"])
        self.assertIsNone(got["moments_per_hour"])
        self.assertIsNone(got["covered_fraction"])

    def test_an_unusable_rate_still_reports_the_frame_counts(self):
        sm = film(total_frames=1000, rate="0/0", moments=[mom("m1", 0, 100)])
        got = coverage.density(sm, None)
        self.assertIsNone(got["runtime_seconds"])
        self.assertIsNone(got["moments_per_hour"])
        self.assertEqual(got["covered_frames"], 100)
        self.assertEqual(got["covered_fraction"], 0.1)


class AnomalyTests(unittest.TestCase):
    """Every clamp the strip makes silently has to be sayable somewhere."""

    def test_a_clean_map_has_nothing_to_report(self):
        sm = film(total_frames=1000, moments=[mom("m1", 100, 200)])
        self.assertEqual(coverage.anomalies(sm), [])

    def test_an_inverted_moment_is_reported_rather_than_silently_clamped(self):
        found = coverage.anomalies(film(total_frames=1000, moments=[mom("m7", 500, 100)]))
        self.assertEqual(len(found), 1)
        self.assertIn("m7", found[0])
        self.assertIn("before it starts", found[0])

    def test_a_moment_past_the_end_is_reported_as_undrawn(self):
        """It is dropped from the strip, so the only place it can be seen is here."""
        found = coverage.anomalies(film(total_frames=1000, moments=[mom("m8", 1200, 1300)]))
        self.assertEqual(len(found), 1)
        self.assertIn("not drawn", found[0])

    def test_a_moment_overrunning_the_end_is_reported_as_clamped(self):
        found = coverage.anomalies(film(total_frames=1000, moments=[mom("m9", 900, 1200)]))
        self.assertEqual(len(found), 1)
        self.assertIn("clamped", found[0])

    def test_a_film_with_no_moments_is_reported_as_a_finding(self):
        """The highest-consequence message in the module: the whole film is one gap."""
        found = coverage.anomalies(film(total_frames=1000))
        self.assertEqual(len(found), 1)
        self.assertIn("one gap", found[0])

    def test_an_unknown_length_is_reported_because_no_strip_can_be_drawn(self):
        found = coverage.anomalies(film(total_frames=None, duration_s=None,
                                        moments=[mom("m1", 0, 100)]))
        self.assertEqual(len(found), 1)
        self.assertIn("total_frames", found[0])

    def test_an_unknown_length_is_reported_once_and_not_again_per_moment(self):
        """Nothing is drawn at all without a runtime, so every moment would earn the same line and
        bury the one line that explains why."""
        found = coverage.anomalies(film(total_frames=None, duration_s=None,
                                        moments=[mom("m1", 500, 100), mom("m2", -5, -2)]))
        self.assertEqual(len(found), 1)
        self.assertIn("total_frames", found[0])

    def test_a_moment_with_no_start_frame_is_reported_rather_than_read_as_frame_zero(self):
        """A missing start used to hand back a clean bill of health while painting the head of the
        film. anomalies is the only surface that can say the moment was not drawn."""
        m = mom("m1", 0, 500)
        del m["start_frame"]
        found = coverage.anomalies(film(total_frames=1000, moments=[m]))
        self.assertEqual(len(found), 1)
        self.assertIn("no start_frame", found[0])
        self.assertIn("not drawn", found[0])

    def test_a_moment_with_no_end_frame_is_not_reported_as_ending_at_frame_zero(self):
        """It used to read 'ends at 0', a number the map never recorded. The diagnostic channel is
        the one surface that cannot afford to describe something that did not happen."""
        m = mom("m4", 400, 500)
        m["end_frame"] = None
        found = coverage.anomalies(film(total_frames=1000, moments=[m]))
        self.assertEqual(len(found), 1)
        self.assertIn("no end_frame", found[0])
        self.assertNotIn("ends at 0", found[0])

    def test_a_moment_entirely_before_the_film_is_reported_as_undrawn_not_clamped_to_zero(self):
        """It said 'clamped to frame 0' for a moment the strip drops: a false claim of coverage at
        the head, which is the one place a false claim of coverage costs most."""
        sm = film(total_frames=1000, moments=[mom("m5", -300, -100)])
        self.assertIsNone(coverage.moment_span(sm["moments"][0], 1000))
        found = coverage.anomalies(sm)
        self.assertEqual(len(found), 1)
        self.assertIn("not drawn", found[0])
        self.assertNotIn("clamped", found[0])

    def test_an_inverted_moment_before_the_film_is_reported_once_as_undrawn(self):
        """start -1 end -5 printed two clamps, neither of which happened: the inversion fix runs
        before the negative clamp, so the moment is dropped and nothing said so."""
        sm = film(total_frames=1000, moments=[mom("m2", -1, -5)])
        self.assertIsNone(coverage.moment_span(sm["moments"][0], 1000))
        found = coverage.anomalies(sm)
        self.assertEqual(len(found), 1)
        self.assertIn("not drawn", found[0])
        self.assertNotIn("marks the strip", found[0])

    def test_an_inverted_moment_past_the_end_is_not_reported_as_marking_the_strip(self):
        """It printed 'so it still marks the strip' and 'it has no column and is not drawn' about
        the same moment, one line after the other."""
        found = coverage.anomalies(film(total_frames=1000, moments=[mom("m6", 1200, 100)]))
        self.assertEqual(len(found), 1)
        self.assertIn("not drawn", found[0])
        self.assertNotIn("marks the strip", found[0])

    def test_a_moment_straddling_the_head_is_reported_as_clamped_and_is_really_drawn(self):
        """The real clamps have to survive the fix that stopped inventing the fake ones: this moment
        is drawn from frame 0, and the message says so truthfully."""
        sm = film(total_frames=1000, moments=[mom("m3", -50, 100)])
        self.assertEqual(coverage.moment_span(sm["moments"][0], 1000), (0, 100))
        found = coverage.anomalies(sm)
        self.assertEqual(len(found), 1)
        self.assertIn("clamped to frame 0", found[0])
        self.assertEqual([r["index"] for r in coverage.strip(sm, 10) if not r["empty"]], [0])


class TextStripTests(unittest.TestCase):
    """The terminal view exists so a 40-minute hole is visible without reading 1080 dicts."""

    def test_an_unflagged_film_is_a_line_of_dots(self):
        rows = coverage.strip(film(total_frames=1000), 10)
        self.assertEqual(coverage.text_strip(rows), "..........")

    def test_a_flagged_column_shows_its_severity(self):
        sm = film(total_frames=1000, moments=[mom("m1", 300, 400, severity=5)])
        self.assertEqual(coverage.text_strip(coverage.strip(sm, 10)), "...5......")

    def test_a_column_the_film_has_no_frames_for_is_neither_flagged_nor_a_gap(self):
        rows = coverage.strip(film(total_frames=3), 10)
        self.assertEqual(coverage.text_strip(rows), "   .  .  .")

    def test_no_strip_is_an_empty_line_rather_than_an_error(self):
        self.assertEqual(coverage.text_strip([]), "")
        self.assertEqual(coverage.text_strip(None), "")


class RealFilmTests(unittest.TestCase):
    """The scenario the module was specified from: a feature whose first finding is at 40 minutes."""

    def setUp(self):
        self.sm = film(moments=[
            mom("m1", at(40), at(40) + 300),
            mom("m2", at(40) + 400, at(40) + 700, severity=5),
            mom("m3", at(41), at(41) + 240, decision="black_box"),
            mom("m4", at(72), at(72) + 180, category="language", label="profanity", severity=2),
        ])

    def test_the_longest_unflagged_stretch_is_the_top_finding(self):
        """This film stops being flagged at 72 minutes and runs to 115, so the 43-minute tail
        outranks the 40-minute head. Ranking is by length, never by position."""
        found = coverage.gaps(self.sm, RATE, min_seconds=60.0)
        self.assertEqual(found[0]["end_frame"], TOTAL)
        self.assertTrue(2500 < found[0]["seconds"] < 2620, found[0]["seconds"])

    def test_the_forty_minute_head_gap_is_reported_even_when_it_is_not_the_longest(self):
        """The head is the case a pairwise scan between moments produces no row for at all,
        whatever its rank."""
        found = coverage.gaps(self.sm, RATE, min_seconds=60.0)
        self.assertEqual(found[1]["start_frame"], 0)
        self.assertEqual(found[1]["end_frame"], at(40))
        self.assertTrue(2300 < found[1]["seconds"] < 2450, found[1]["seconds"])

    def test_the_stretch_between_the_two_clusters_is_the_third_finding(self):
        """31 unflagged minutes in the middle of a film is where a miss hides most comfortably:
        there are findings on both sides of it, so the film looks reviewed."""
        found = coverage.gaps(self.sm, RATE, min_seconds=60.0)
        self.assertEqual(len(found), 3)
        self.assertTrue(1800 < found[2]["seconds"] < 1900, found[2]["seconds"])

    def test_the_strip_is_one_column_per_point_of_the_window(self):
        rows = coverage.strip(self.sm)
        self.assertEqual(len(rows), coverage.DEFAULT_BINS)
        self.assertEqual(len(rows), 1080)

    def test_almost_the_whole_strip_is_empty_and_says_so(self):
        """Four moments over 115 minutes is under 1% of the film. If the strip did not make that
        obvious it would not be worth drawing."""
        rows = coverage.strip(self.sm)
        empty = [r for r in rows if r["empty"]]
        self.assertGreater(len(empty), 1040)
        self.assertLess(coverage.density(self.sm, RATE)["covered_fraction"], 0.01)

    def test_the_head_of_the_text_strip_is_unbroken_dots(self):
        line = coverage.text_strip(coverage.strip(self.sm))
        first_flagged = line.index("4") if "4" in line else line.index("5")
        self.assertEqual(line[:first_flagged], "." * first_flagged)
        self.assertGreater(first_flagged, 300)

    def test_undecided_work_is_reported_next_to_the_coverage(self):
        got = coverage.density(self.sm, RATE)
        self.assertEqual(got["moments"], 4)
        self.assertEqual(got["undecided"], 3)
        self.assertTrue(0 < got["moments_per_hour"] < 10, got["moments_per_hour"])

    def test_the_map_is_well_formed_enough_that_nothing_is_clamped(self):
        self.assertEqual(coverage.anomalies(self.sm), [])


if __name__ == "__main__":
    unittest.main()
