"""describe.py: which stretches get a line, what the model is asked, and what may reach a frame."""

import json
import os
import shutil
import tempfile
import threading
import unittest

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it
import describe

RATE = "24/1"          # one frame is 1/24 s, so the arithmetic below can be read


def track(mid, a, b):
    return {"id": mid, "start_frame": a, "end_frame": b}


def moment(mid, label, category="violence"):
    return {"id": mid, "label": label, "category": category, "decision": "blackout"}


class CoveredTests(unittest.TestCase):
    def test_overlapping_and_touching_filters_are_one_black_stretch(self):
        t = [track("a", 100, 200), track("b", 150, 260), track("c", 260, 300), track("d", 400, 500)]
        self.assertEqual(describe.covered(t), [(100, 300), (400, 500)])

    def test_an_empty_span_covers_nothing(self):
        self.assertEqual(describe.covered([track("a", 10, 10)]), [])
        self.assertEqual(describe.covered(None), [])


class PieceTests(unittest.TestCase):
    def test_a_stretch_is_cut_where_the_shot_changes(self):
        shots = [[0, 240], [240, 480], [480, 720]]
        self.assertEqual(describe.pieces(0, 720, shots, RATE), [(0, 240), (240, 480), (480, 720)])

    def test_a_shot_too_short_to_read_joins_the_one_before(self):
        # 10 s, then 1 s, then 10 s: the one-second shot is not a line of its own.
        shots = [[0, 240], [240, 264], [264, 504]]
        got = describe.pieces(0, 504, shots, RATE)
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[-1][1], 504)
        for lo, hi in got:
            self.assertGreaterEqual(hi - lo, int(describe.MIN_SECONDS * 24))

    def test_a_short_first_shot_joins_the_next(self):
        shots = [[0, 24], [24, 264]]
        self.assertEqual(describe.pieces(0, 264, shots, RATE), [(0, 264)])

    def test_a_short_last_shot_joins_the_one_before(self):
        shots = [[0, 240], [240, 250]]
        self.assertEqual(describe.pieces(0, 250, shots, RATE), [(0, 250)])

    def test_a_long_shot_is_cut_evenly(self):
        got = describe.pieces(0, 24 * 30, [], RATE)             # 30 s, one shot
        self.assertEqual(len(got), 3)
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[-1][1], 24 * 30)
        for (lo, hi), (lo2, _hi2) in zip(got, got[1:]):
            self.assertEqual(hi, lo2)                           # no gap, no overlap
        for lo, hi in got:
            self.assertLessEqual(hi - lo, int(describe.MAX_SECONDS * 24))

    def test_the_first_span_is_long_enough_for_the_reason_and_a_sentence(self):
        """The reason is new where a black stretch begins and is read first, so the first
        span takes in the shots after it until it lasts OPEN_SECONDS."""
        shots = [[0, 100], [100, 200], [200, 440], [440, 680]]  # 4.2 s, 4.2 s, 10 s, 10 s
        got = describe.pieces(0, 680, shots, RATE)
        self.assertEqual(got, [(0, 200), (200, 440), (440, 680)])
        self.assertGreaterEqual((got[0][1] - got[0][0]) / 24.0, describe.OPEN_SECONDS)

    def test_a_stretch_shorter_than_an_opening_is_one_span(self):
        self.assertEqual(describe.pieces(0, 150, [[0, 100], [100, 150]], RATE), [(0, 150)])

    def test_every_frame_of_the_stretch_is_in_exactly_one_piece(self):
        shots = [[k, k + 37] for k in range(0, 2000, 37)]
        got = describe.pieces(113, 1877, shots, RATE)
        self.assertEqual(got[0][0], 113)
        self.assertEqual(got[-1][1], 1877)
        self.assertEqual(sum(hi - lo for lo, hi in got), 1877 - 113)

    def test_shot_changes_outside_the_stretch_do_not_cut_it(self):
        self.assertEqual(describe.pieces(100, 200, [[0, 100], [100, 200], [200, 300]], RATE),
                         [(100, 200)])

    def test_an_unknown_rate_makes_no_pieces(self):
        self.assertEqual(describe.pieces(0, 100, [], None), [])


class SampleTests(unittest.TestCase):
    def test_frames_are_spread_inside_the_span_in_order(self):
        got = describe.sample_frames(1000, 1100)
        self.assertEqual(got, [1020, 1050, 1080])

    def test_a_tiny_span_does_not_repeat_a_frame(self):
        self.assertEqual(describe.sample_frames(5, 6), [5])


class ReasonTests(unittest.TestCase):
    def test_the_reason_is_what_the_caption_would_call_it(self):
        t = [track("m1", 0, 100)]
        m = [moment("m1", "Graphic Violence")]
        self.assertEqual(describe.reasons_at(50, t, m), ["graphic violence"])

    def test_two_filters_on_one_frame_give_both_earliest_first(self):
        t = [track("m2", 20, 100), track("m1", 0, 100)]
        m = [moment("m1", "Graphic Violence"), moment("m2", "Nudity & Immodesty", "nudity")]
        self.assertEqual(describe.reasons_at(50, t, m), ["graphic violence", "nudity"])
        self.assertEqual(describe.reasons_at(10, t, m), ["graphic violence"])

    def test_the_end_frame_is_not_covered(self):
        self.assertEqual(describe.reasons_at(100, [track("m1", 0, 100)],
                                             [moment("m1", "Graphic Violence")]), [])


class PlanTests(unittest.TestCase):
    def test_a_stretch_too_short_to_read_gets_no_line(self):
        t = [track("m1", 0, 48)]                                # two seconds
        self.assertEqual(describe.plan(t, [moment("m1", "Sex", "sexual")], [], RATE), [])
        # Five seconds: the reason takes three of them, and nothing worth saying fits in two.
        t = [track("m1", 0, 120)]
        self.assertEqual(describe.plan(t, [moment("m1", "Sex", "sexual")], [], RATE), [])
        t = [track("m1", 0, 144)]                               # six
        self.assertEqual(len(describe.plan(t, [moment("m1", "Sex", "sexual")], [], RATE)), 1)

    def test_the_opening_span_knows_how_much_reason_is_read_before_it(self):
        t = [track("m1", 0, 720)]
        got = describe.plan(t, [moment("m1", "Graphic Violence")],
                            [[0, 240], [240, 480], [480, 720]], RATE)
        self.assertEqual([s["lead"] for s in got],
                         [len("Graphic violence — picture blacked out"), 0, 0])

    def test_a_span_asks_for_as_many_words_as_its_time_can_be_read_in(self):
        t = [track("m1", 0, 504)]
        got = describe.plan(t, [moment("m1", "Graphic Violence")],
                            [[0, 168], [168, 336], [336, 504]], RATE)
        # 7 s each. The first loses three seconds to the reason; the others have all seven.
        self.assertEqual(got[0]["words"], describe.words_for(7.0, 38))
        self.assertEqual(got[0]["words"], 8)
        self.assertEqual(got[1]["words"], describe.MAX_WORDS)

    def test_words_for(self):
        self.assertEqual(describe.words_for(12.0), describe.MAX_WORDS)
        self.assertEqual(describe.words_for(4.0), 8)            # 52 characters
        self.assertEqual(describe.words_for(7.0, 38), 8)        # 4 s left after the reason
        self.assertEqual(describe.words_for(1.0), describe.MIN_ASK_WORDS)
        self.assertEqual(describe.words_for(5.5, 51), describe.MIN_ASK_WORDS)

    def test_two_filters_at_once_are_both_read_first(self):
        t = [track("m1", 0, 480), track("m2", 0, 480)]
        ms = [moment("m1", "Graphic Violence"), moment("m2", "Sex", "sexual")]
        lines = describe.captions.lines_for(t, ms, RATE)
        self.assertEqual(describe.lead_chars(0, t, lines), sum(len(v) for v in lines.values()))
        self.assertEqual(describe.lead_chars(480, t, lines), 0)

    def test_each_span_carries_its_frames_and_reason(self):
        t = [track("m1", 0, 240)]
        got = describe.plan(t, [moment("m1", "Graphic Violence")], [], RATE)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["id"], "d0001")
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (0, 240))
        self.assertEqual(got[0]["frames"], [48, 120, 192])
        self.assertEqual(got[0]["reasons"], ["graphic violence"])

    def test_spans_never_leave_the_black(self):
        t = [track("m1", 100, 700), track("m2", 2000, 2400)]
        black = describe.covered(t)
        for s in describe.plan(t, [], [[k, k + 100] for k in range(0, 3000, 100)], RATE):
            self.assertTrue(any(a <= s["start_frame"] and s["end_frame"] <= b for a, b in black))
            for f in s["frames"]:
                self.assertTrue(s["start_frame"] <= f < s["end_frame"])

    def test_the_fence(self):
        t = [track("m1", 0, 24 * 10000)]
        self.assertEqual(len(describe.plan(t, [], [], RATE, limit=7)), 7)

    def test_other_writing_read_in_a_span_leaves_the_sentence_fewer_words(self):
        """pass2 hands in the film's own captions of a MUTED scene (spoken.py): there they are
        read and not heard, so the sentence above them is asked for less."""
        t = [track("m1", 0, 240)]
        plain = describe.plan(t, [moment("m1", "Graphic Violence")], [], RATE)
        asked = []

        def busy(lo, hi):
            asked.append((lo, hi))
            return 75
        got = describe.plan(t, [moment("m1", "Graphic Violence")], [], RATE, busy=busy)
        self.assertEqual([(s["start_frame"], s["end_frame"]) for s in got], asked)
        self.assertEqual(got[0]["lead"], plain[0]["lead"] + 75)
        self.assertLess(got[0]["words"], plain[0]["words"])
        quiet = describe.plan(t, [moment("m1", "Graphic Violence")], [], RATE, busy=lambda a, b: 0)
        self.assertEqual(quiet, plain)


class QuestionTests(unittest.TestCase):
    def test_the_model_is_told_why_the_scene_was_filtered(self):
        q = describe.question(["graphic violence"], 3)
        self.assertIn("because it contains graphic violence", q)
        self.assertIn("3 frames", q)

    def test_a_body_reason_is_named_too(self):
        """A model cannot say what happened in a scene it is not told is a sex scene
        (user-dictated 2026-12-27: the line conveys "what happened literally or for the
        plot"). What keeps the answer decent is the instruction and the screen."""
        for r in describe.BODY_REASONS:
            q = describe.question([r], 1)
            self.assertIn("because it contains %s." % r, q)
            self.assertIn("Do not describe bodies", q)

    def test_two_reasons_are_both_named(self):
        q = describe.question(["nudity", "graphic violence"], 1)
        self.assertIn("nudity and graphic violence", q)

    def test_a_short_span_asks_for_fewer_words(self):
        q = describe.question(["graphic violence"], 3, words=8)
        self.assertIn("at most 8 words", q)
        self.assertNotIn("at most %d words" % describe.MAX_WORDS, q)
        self.assertIn("at most %d words" % describe.MAX_WORDS,
                      describe.question([], 1, words=99))

    def test_a_different_length_is_a_different_question_and_a_different_answer(self):
        a = {"frames": [1, 2, 3], "reasons": ["graphic violence"], "words": 8}
        self.assertNotEqual(describe.answer_key(a), describe.answer_key(dict(a, words=16)))
        self.assertEqual(describe.answer_key(a), describe.answer_key(dict(a)))

    def test_it_asks_for_the_plot_in_a_sentence_a_line_can_hold(self):
        q = describe.question([], 1)
        self.assertIn("who does what", q)
        self.assertIn("at most %d words" % describe.MAX_WORDS, q)
        self.assertIn("as a parents' guide would", q)
        self.assertNotIn("because", q)


class SoftTests(unittest.TestCase):
    """AT G (user-dictated 2026-12-27: "if the setting is set to 'g' then don't say they had
    sex, say they kissed, lying is okay or revising the statement if the plot is still
    maintained")."""

    def test_only_g_is_softened(self):
        self.assertTrue(describe.soft("G"))
        for tier in ("PG", "PG-13", None, ""):
            self.assertFalse(describe.soft(tier))

    def test_the_g_question_asks_for_a_childs_words(self):
        q = describe.question(["a sex scene"], 3, "G")
        self.assertIn("G-rated version", q)
        self.assertIn("say only that they kiss or are together", q)
        self.assertIn("Never mention sex, nudity or blood", q)
        self.assertNotIn("parents' guide", q)
        self.assertNotEqual(q, describe.question(["a sex scene"], 3, "PG"))
        self.assertEqual(describe.question(["a sex scene"], 3, "PG"),
                         describe.question(["a sex scene"], 3))

    def test_they_had_sex_reads_they_kissed(self):
        for raw, want in (
                ("Two characters have sex in a motel room.", "Two characters kiss in a motel room."),
                ("A man and a woman are having sex.", "A man and a woman kiss."),
                ("A man has sex with a woman in a car.", "A man kisses a woman in a car."),
                ("A couple is making love on a beach.", "A couple kiss on a beach."),
                ("A man sleeps with his neighbour's wife.", "A man kisses his neighbour's wife."),
                ("The two had sex after the party.", "The two kissed after the party.")):
            self.assertEqual(describe.clean(raw, ["a sex scene"], tier="G"), (want, ""), raw)

    def test_at_pg_the_same_sentence_is_left_as_it_was_said(self):
        raw = "Two characters have sex in a motel room."
        self.assertEqual(describe.clean(raw, ["a sex scene"], tier="PG"), (raw, ""))

    def test_what_cannot_be_reworded_is_not_shown_at_g(self):
        for raw in ("A naked man runs down a hotel corridor.",
                    "A man with blood on his face looks at himself in a mirror.",
                    "A man talks to a stripper in a dressing room.",
                    "A man and a woman lie in bed."):
            self.assertEqual(describe.clean(raw, ["nudity"], tier="G"),
                             (None, "not for a G edition"), raw)

    def test_the_plot_still_follows_at_g(self):
        for raw in ("A man is hurt in a fight in a car park.",
                    "Two men argue and one of them leaves.",
                    "A man and a woman kiss in a lift."):
            self.assertEqual(describe.clean(raw, ["graphic violence"], tier="G"), (raw, ""))

    def test_a_g_edition_never_reuses_another_tiers_answer(self):
        span = {"frames": [1, 2, 3], "reasons": ["a sex scene"]}
        self.assertNotEqual(describe.answer_key(span, "G"), describe.answer_key(span, "PG"))
        self.assertEqual(describe.answer_key(span, "PG"), describe.answer_key(span))

    def test_the_tier_reaches_the_worker_and_the_screen(self):
        sp = [{"id": "d0001", "start_frame": 0, "end_frame": 240, "frames": [1, 2, 3],
               "reasons": ["a sex scene"]}]
        spec = describe.worker_spec(sp, {"d0001": ["/a.jpg"]}, "/m", tier="G")
        self.assertIn("G-rated version", spec["items"][0]["question"])
        answers = {describe.answer_key(sp[0], "G"): "Two characters have sex in a motel room."}
        got, dropped = describe.notes(sp, answers, tier="G")
        self.assertEqual([n["text"] for n in got], ["Two characters kiss in a motel room."])
        self.assertEqual(describe.notes(sp, answers, tier="PG"), ([], {"not described": 1}))


class CleanTests(unittest.TestCase):
    def ok(self, raw, want, reasons=None, banned=None):
        self.assertEqual(describe.clean(raw, reasons, banned), (want, ""))

    def no(self, raw, why, reasons=None, banned=None):
        self.assertEqual(describe.clean(raw, reasons, banned), (None, why))

    def test_one_sentence_capitalised_and_stopped(self):
        self.ok("two men are fighting in a restaurant. The lighting is dim and moody.",
                "Two men are fighting in a restaurant.")

    def test_the_medium_is_not_the_subject(self):
        self.ok("The image shows a man driving a car at night.", "A man driving a car at night.")
        self.ok("In this movie scene, there are two people standing near a red car.",
                "Two people standing near a red car.")
        self.ok(" Assistant: The scene shows a woman running down a corridor",
                "A woman running down a corridor.")

    def test_an_answer_that_says_nothing_is_dropped(self):
        self.no("This is a movie scene.", "says nothing")
        self.no("", "empty")
        self.no("A man.", "says nothing")
        self.no("The image is a black screen with nothing visible.", "says nothing")

    def test_what_happened_is_said_plainly(self):
        """User-dictated 2026-12-27: "the explanations should still convey what happened
        literally or for the plot". The first screen dropped all of these."""
        for raw, reasons in (
                ("Two characters have sex in a motel room.", ["a sex scene"]),
                ("A man and a woman are kissing on a sofa.", ["kissing"]),
                ("A naked man runs down a hotel corridor.", ["nudity"]),
                ("A man with blood on his face looks at himself in a mirror.", ["graphic violence"]),
                ("A wounded man is carried into a house and laid on a table.", ["graphic violence"]),
                ("A man is shot in the back seat of a car.", ["graphic violence"]),
                ("A woman overdoses and is given an injection.", ["medical"]),
                ("A man walks along a rain-soaked street.", ["violence"])):
            self.assertEqual(describe.clean(raw, reasons), (raw, ""), raw)

    def test_a_body_put_as_something_to_look_at_is_dropped(self):
        """The same day: "censored things shouldn't be gratified or 'smut described'"."""
        for raw in ("Several women in lingerie sit at a table.",
                    "A man watches a woman in a revealing outfit walk down an alley.",
                    "A topless dancer leans over a man in a chair.",
                    "A man is caressing a woman on a bed."):
            self.no(raw, "describes a body")

    def test_an_injury_dwelt_on_is_dropped(self):
        for raw in ("A man with a severed hand lies on the floor.",
                    "Blood splatters across the wall behind a man.",
                    "A man lies in a pool of blood on a kitchen floor.",
                    "A man performs a gruesome procedure on another person."):
            self.no(raw, "dwells on an injury")

    def test_what_is_going_on_may_be_said(self):
        self.ok("Two men are fighting with a large metal object in a restaurant.",
                "Two men are fighting with a large metal object in a restaurant.",
                ["graphic violence"])
        self.ok("A man points a gun at another man in a car park",
                "A man points a gun at another man in a car park.", ["graphic violence"])

    def test_a_child_in_a_scene_filtered_for_a_body_is_not_described_at_all(self):
        self.no("A girl is sitting on a chair in a room.", "names a child", ["nudity"])
        self.no("A boy stands beside a woman in a kitchen.", "names a child", ["a sex scene"])
        self.ok("A boy stands beside a woman in a kitchen.",
                "A boy stands beside a woman in a kitchen.", ["graphic violence"])

    def test_a_child_is_never_in_a_sentence_about_a_body_whatever_the_reason(self):
        self.no("A naked boy runs across a yard.", "names a child", ["graphic violence"])
        self.no("A man kisses a girl in a car.", "names a child", [])

    def test_a_word_the_film_filters_is_never_printed(self):
        banned = lambda w: w in ("damn", "hell")                      # noqa: E731
        self.no("A man holds a sign that says damn you.", "prints a filtered word", None, banned)
        self.ok("A man holds a sign above his head.", "A man holds a sign above his head.",
                None, banned)

    def test_the_question_handed_back_is_dropped(self):
        self.no("The viewer has chosen not to see this scene because it contains violence.",
                "repeats the question")

    def test_a_model_stuck_in_a_loop_is_dropped(self):
        self.no("A table with a box, a box, a box, a box and a phone.", "repeats itself")

    def test_a_long_sentence_is_cut_at_a_clause_and_still_stopped(self):
        raw = ("A man in a dark jacket walks slowly along a rain-soaked street at night, past "
               "shuttered shops and a row of parked cars that stretch into the distance")
        text, why = describe.clean(raw, limit=90)
        self.assertEqual(why, "")
        self.assertEqual(text, "A man in a dark jacket walks slowly along a rain-soaked street at night.")

    def test_a_long_sentence_with_no_clause_sheds_the_words_it_cannot_end_on(self):
        raw = "A man walks out of a shop and gets into a car and drives away with another man in the back"
        text, why = describe.clean(raw, limit=50)
        self.assertEqual((text, why), ("A man walks out of a shop and gets into a car.", ""))

    def test_an_answer_the_model_ran_out_of_room_for_ends_where_a_sentence_can(self):
        """MEASURED 2026-12-27 on Drive: at 48 tokens a third of the answers stopped
        mid-clause, and "...looking at another man who is." went on the frame."""
        self.ok("A man stands with his arms crossed, looking at another man who is",
                "A man stands with his arms crossed, looking at another man.")
        self.ok("A man stands with his arms crossed, looking at another man.",
                "A man stands with his arms crossed, looking at another man.")

    def test_a_line_fits_the_limit(self):
        pool = ("walks", "past", "shops", "cars", "trees", "houses", "fences")
        raw = "A man " + " ".join(pool[k % len(pool)] for k in range(80))
        for limit in (40, 90, describe.MAX_CHARS):
            text, why = describe.clean(raw, limit=limit)
            self.assertEqual(why, "")
            self.assertLessEqual(len(text), limit + 1)


class NoteTests(unittest.TestCase):
    def spans(self):
        t = [track("m1", 0, 720)]
        return describe.plan(t, [moment("m1", "Graphic Violence")],
                             [[0, 240], [240, 480], [480, 720]], RATE)

    def test_a_span_with_a_clean_answer_becomes_a_note(self):
        sp = self.spans()
        answers = {describe.answer_key(sp[0]): "Two men are fighting in a kitchen.",
                   describe.answer_key(sp[1]): "Blood splatters across the wall.",
                   describe.answer_key(sp[2]): "A man walks out of the room."}
        got, dropped = describe.notes(sp, answers)
        self.assertEqual([(n["start_frame"], n["end_frame"], n["text"]) for n in got],
                         [(0, 240, "Two men are fighting in a kitchen."),
                          (480, 720, "A man walks out of the room.")])
        self.assertEqual(dropped, {"dwells on an injury": 1})

    def test_neighbours_saying_the_same_thing_are_one_note(self):
        sp = self.spans()
        answers = dict((describe.answer_key(s), "Two men are fighting in a kitchen.") for s in sp)
        got, _ = describe.notes(sp, answers)
        self.assertEqual([(n["start_frame"], n["end_frame"]) for n in got], [(0, 720)])

    def test_the_same_sentence_across_a_gap_is_two_notes(self):
        sp = self.spans()
        answers = {describe.answer_key(sp[0]): "Two men are fighting in a kitchen.",
                   describe.answer_key(sp[2]): "Two men are fighting in a kitchen."}
        got, dropped = describe.notes(sp, answers)
        self.assertEqual(len(got), 2)
        self.assertEqual(dropped, {"not described": 1})

    # --- readable in the time it is up (user-dictated 2026-12-27) ---

    def timed(self, seconds, lead=0, starts=0):
        """Spans back to back, each `seconds[i]` long; the first carries `lead`."""
        out, at = [], starts
        for i, sec in enumerate(seconds):
            n = int(round(sec * 24))
            out.append({"id": "d%04d" % (i + 1), "start_frame": at, "end_frame": at + n,
                        "frames": [at + 1, at + 2, at + 3], "reasons": ["graphic violence"],
                        "lead": lead if i == 0 else 0, "words": 16})
            at += n
        return out

    def say(self, spans, *lines):
        return dict((describe.answer_key(s), t) for s, t in zip(spans, lines) if t)

    def test_what_else_is_read_in_a_borrowed_span_counts_against_the_line(self):
        """The film's own captions in a muted scene are in each span's lead (plan's `busy`):
        a line that holds the next span's time shares it with what is read there."""
        line = "A man is attacked in a lift while the driver looks on."
        sp = self.timed([3, 3], lead=38)
        got, dropped = describe.notes(sp, self.say(sp, line), rate="24/1")
        self.assertEqual([(n["start_frame"], n["end_frame"]) for n in got], [(0, 144)])
        sp = self.timed([3, 3], lead=38)
        sp[1]["lead"] = 60                                  # four seconds of dialogue to read
        got, dropped = describe.notes(sp, self.say(sp, line), rate="24/1")
        self.assertEqual(got, [])
        self.assertEqual(dropped.get("no time to read"), 1)

    def test_every_note_can_be_read_in_its_time(self):
        import captions
        sp = self.timed([7, 4, 5, 12, 4, 9], lead=38)
        lines = ["A man is attacked in a lift and the driver fights back, kicking him down.",
                 "The driver walks out and a woman watches the doors close on him slowly.",
                 "Two men talk.",
                 "A man with a hammer threatens another man in a room full of mirrors, twice.",
                 "A woman waits in a car outside while the engine runs and nobody comes out.",
                 "He drives away."]
        got, _dropped = describe.notes(sp, self.say(sp, *lines), rate=RATE)
        self.assertTrue(got)
        for n in got:
            up = (n["end_frame"] - n["start_frame"]) / 24.0
            lead = 38 if n["start_frame"] == 0 else 0
            self.assertLessEqual(captions.read_seconds(n["text"]) + captions.read_seconds(lead),
                                 up + 1e-6, n)

    def test_a_sentence_that_fits_is_left_alone(self):
        sp = self.timed([10])
        got, dropped = describe.notes(sp, self.say(sp, "Two men are fighting in a kitchen."),
                                      rate=RATE)
        self.assertEqual(got[0]["text"], "Two men are fighting in a kitchen.")
        self.assertEqual(dropped, {})

    def test_one_too_long_for_its_span_is_cut_at_a_clause(self):
        long_ = "A man is attacked in a lift, and the driver fights back with his boots."
        sp = self.timed([4.5])                                  # 60 characters
        got, _d = describe.notes(sp, self.say(sp, long_), rate=RATE)
        self.assertEqual(got[0]["text"], "A man is attacked in a lift, and the driver fights back.")
        sp = self.timed([3.0])                                  # 37
        got, _d = describe.notes(sp, self.say(sp, long_), rate=RATE)
        self.assertEqual(got[0]["text"], "A man is attacked in a lift.")

    def test_the_reason_above_an_opening_sentence_is_read_first(self):
        text = "Two men are fighting in a kitchen and one falls."       # 48 characters: 3.7 s
        alone = self.timed([4.0])
        self.assertEqual(describe.notes(alone, self.say(alone, text), rate=RATE)[0][0]["text"],
                         text)
        opening = self.timed([4.0], lead=38)                    # 3 s of it go to the reason
        got, dropped = describe.notes(opening, self.say(opening, text), rate=RATE)
        self.assertEqual(got, [])
        self.assertEqual(dropped, {"no time to read": 1})

    def test_one_that_cannot_be_cut_takes_the_time_of_the_span_after_it(self):
        # Four seconds, three of them the reason's: seven characters of room, and no sentence
        # is seven characters. With the six seconds after it, it can be read whole.
        sp = self.timed([4, 6], lead=38)
        long_ = "A man with a hammer threatens another man in a room full of mirrors"
        got, dropped = describe.notes(sp, self.say(sp, long_ + ".", "Somebody leaves the room."),
                                      rate=RATE)
        self.assertEqual([(n["start_frame"], n["end_frame"]) for n in got], [(0, 240)])
        self.assertEqual(got[0]["text"], long_ + ".")
        self.assertEqual(dropped, {"gave its time to the line before": 1})

    def test_it_never_takes_time_from_another_black_stretch(self):
        a = self.timed([2.0])
        b = self.timed([10.0], starts=1000)
        long_ = "A man with a hammer threatens another man in a room full of mirrors."
        got, dropped = describe.notes(a + [dict(b[0], id="d0002")],
                                      self.say(a + b, long_, "Somebody leaves the room."),
                                      rate=RATE)
        self.assertEqual([n["text"] for n in got], ["Somebody leaves the room."])
        self.assertEqual(dropped, {"no time to read": 1})

    def test_no_sentence_stays_up_past_the_longest_hold(self):
        sp = self.timed([3, 12, 12])
        long_ = " ".join(["word"] * 22) + "."                   # 110 characters: 7.8 s
        got, _d = describe.notes(sp, self.say(sp, long_, None, None), rate=RATE)
        for n in got:
            self.assertLessEqual((n["end_frame"] - n["start_frame"]) / 24.0,
                                 describe.MAX_HOLD_SECONDS)

    def test_without_a_rate_nothing_is_timed(self):
        sp = self.timed([2.0])
        long_ = "A man with a hammer threatens another man in a room full of mirrors."
        self.assertEqual(describe.notes(sp, self.say(sp, long_))[0][0]["text"], long_)

    def test_fitted(self):
        self.assertEqual(describe.fitted("Two men talk.", 40), "Two men talk.")
        self.assertEqual(describe.fitted("A man is attacked in a lift, and the driver runs.", 30),
                         "A man is attacked in a lift.")
        self.assertIsNone(describe.fitted("A man is attacked in a lift.", 10))
        got = describe.fitted("A man with a hammer threatens another man in a room.", 34)
        self.assertTrue(got.endswith("."))
        self.assertLessEqual(len(got), 34)
        self.assertNotIn(got.rstrip(".").split()[-1], describe.DANGLING)

    def test_the_digest_moves_with_the_words_and_with_the_frames(self):
        a = [{"start_frame": 0, "end_frame": 10, "text": "A."}]
        self.assertEqual(describe.digest(a), describe.digest([dict(a[0], id="x")]))
        self.assertNotEqual(describe.digest(a), describe.digest([dict(a[0], end_frame=11)]))
        self.assertNotEqual(describe.digest(a), describe.digest([dict(a[0], text="B.")]))
        self.assertNotEqual(describe.digest(a), describe.digest([]))


class CommandTests(unittest.TestCase):
    def test_one_frame_is_sought_before_the_input(self):
        cmd = describe.build_frame_command("/x/ffmpeg", "/s/proxy.mp4", 12.5, "/w/f.jpg")
        self.assertEqual(cmd[0], "/x/ffmpeg")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))
        self.assertEqual(cmd[cmd.index("-ss") + 1], "12.500")
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "1")
        self.assertEqual(cmd[-1], "/w/f.jpg")
        self.assertNotIn("-vf", cmd)                       # the proxy is already SDR and small

    def test_the_proxy_keeps_the_films_clock(self):
        self.assertAlmostEqual(describe.frame_seconds(24000, "24000/1001"), 1001.0)
        self.assertEqual(describe.frame_seconds(10, None), 0.0)

    def test_the_spec_asks_one_question_a_span_with_its_frames(self):
        sp = [{"id": "d0001", "frames": [1, 2, 3], "reasons": ["graphic violence"]},
              {"id": "d0002", "frames": [7], "reasons": []}]
        spec = describe.worker_spec(sp, {"d0001": ["/a.jpg", "/b.jpg", "/c.jpg"]}, "/repo/model")
        self.assertEqual(spec["model"], "/repo/model")
        self.assertEqual([i["id"] for i in spec["items"]], ["d0001"])   # no picture, no question
        self.assertEqual(spec["items"][0]["images"], ["/a.jpg", "/b.jpg", "/c.jpg"])
        self.assertIn("3 frames", spec["items"][0]["question"])


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, describe.FILE_NAME)

    def test_answers_come_back(self):
        describe.save_answers(self.path, {"k": "A man walks."})
        self.assertEqual(describe.load_answers(self.path), {"k": "A man walks."})
        self.assertFalse(os.path.exists(self.path + ".part"))

    def test_another_model_or_wording_starts_again(self):
        describe.save_answers(self.path, {"k": "A man walks."}, ident="other/w0/f1")
        self.assertEqual(describe.load_answers(self.path), {})

    def test_a_broken_file_is_no_answers(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(describe.load_answers(self.path), {})
        self.assertEqual(describe.load_answers(os.path.join(self.tmp, "absent.json")), {})

    def test_the_key_moves_with_the_frames_and_the_question(self):
        a = {"frames": [1, 2, 3], "reasons": ["graphic violence"]}
        self.assertEqual(describe.answer_key(a), describe.answer_key(dict(a, id="d9")))
        self.assertNotEqual(describe.answer_key(a), describe.answer_key(dict(a, frames=[1, 2, 4])))
        self.assertNotEqual(describe.answer_key(a), describe.answer_key(dict(a, reasons=["violence"])))


def model_folder(path, name="Test-VL-1B", revision="abcdef0123456789", files=None):
    """A stand-in model folder: a manifest and files of the sizes it gives."""
    os.makedirs(path)
    files = files or {"config.json": 2, "model-00001-of-00002.safetensors": 9,
                      "model-00002-of-00002.safetensors": 5, "tokenizer.json": 3}
    for n, size in files.items():
        with open(os.path.join(path, n), "wb") as f:
            f.write(b"x" * size)
    with open(os.path.join(path, describe.MANIFEST), "w") as f:
        json.dump({"schema": 1, "name": name, "source": "org/" + name, "revision": revision,
                   "license": "apache-2.0",
                   "files": [{"name": n, "bytes": size, "sha256": "0" * 64}
                             for n, size in sorted(files.items())]}, f)
    return path


class EnsureTests(unittest.TestCase):
    """The orchestration, with the model and ffmpeg stood in for. A description is never a
    gate: every failure here must come back as a reason, not as an exception."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.model = model_folder(os.path.join(self.tmp, "model"))
        self.proxy = os.path.join(self.tmp, "proxy.mp4")
        open(self.proxy, "w").close()
        self.work = os.path.join(self.tmp, "work")
        self.tracks = [track("m1", 0, 480)]
        self.moments = [moment("m1", "Graphic Violence")]
        self.shots = [[0, 240], [240, 480]]
        self.asked = []
        self._run_capture, self._run_describe = describe.procs.run_capture, describe.worker.run_describe
        self.addCleanup(setattr, describe.procs, "run_capture", self._run_capture)
        self.addCleanup(setattr, describe.worker, "run_describe", self._run_describe)

        class _R(object):
            aborted, returncode, stderr = False, 0, ""

        def fake_capture(cmd, abort=None, **_kw):
            with open(cmd[-1], "wb") as f:
                f.write(b"jpg")
            return _R()

        def fake_describe(spec_json, out_json, on_progress=None, abort=None, **_kw):
            with open(spec_json) as f:
                spec = json.load(f)
            self.asked.append([i["id"] for i in spec["items"]])
            with open(out_json, "w") as f:
                json.dump({"schema": 1, "device": "cpu", "results": [
                    {"id": i["id"], "text": self.says.get(i["id"], "Two men argue in a kitchen.")}
                    for i in spec["items"]]}, f)
            return True, out_json

        self.says = {}
        describe.procs.run_capture = fake_capture
        describe.worker.run_describe = fake_describe

    def ensure(self, **kw):
        args = dict(model_dir=self.model, ffmpeg="/x/ffmpeg")
        args.update(kw)
        return describe.ensure(self.tracks, self.moments, self.shots, RATE,
                               args.pop("proxy", self.proxy), self.work, **args)

    def test_each_span_is_asked_once_and_remembered(self):
        self.says = {"d0001": "Two men argue in a kitchen.", "d0002": "A man leaves the house."}
        got, info = self.ensure()
        self.assertEqual([n["text"] for n in got],
                         ["Two men argue in a kitchen.", "A man leaves the house."])
        self.assertEqual((info["spans"], info["asked"], info["kept"], info["why"]), (2, 2, 2, ""))
        got2, info2 = self.ensure()
        self.assertEqual(got2, got)
        self.assertEqual(info2["asked"], 0)                    # answered from describe.json
        self.assertEqual(len(self.asked), 1)

    def test_nothing_black_asks_nothing(self):
        self.tracks = []
        got, info = self.ensure()
        self.assertEqual((got, info["spans"], self.asked), ([], 0, []))
        self.assertFalse(os.path.exists(self.work))

    def test_no_model_is_a_reason_not_a_failure(self):
        got, info = self.ensure(model_dir=os.path.join(self.tmp, "absent"))
        self.assertEqual(got, [])
        self.assertIn("describing model is not in", info["why"])
        self.assertEqual(self.asked, [])

    def test_no_proxy_is_a_reason_not_a_failure(self):
        got, info = self.ensure(proxy=os.path.join(self.tmp, "absent.mp4"))
        self.assertEqual(got, [])
        self.assertIn("small copy of the film is not there", info["why"])
        got, info = self.ensure(proxy=None)
        self.assertEqual(got, [])
        self.assertTrue(info["why"])

    def test_a_worker_that_fails_is_a_reason_not_a_failure(self):
        describe.worker.run_describe = lambda *a, **k: (False, "could not load the describing model")
        got, info = self.ensure()
        self.assertEqual(got, [])
        self.assertEqual(info["why"], "could not load the describing model")

    def test_a_screened_answer_leaves_its_span_bare(self):
        self.says = {"d0001": "A man lies mutilated on the floor.",
                     "d0002": "A man leaves the house."}
        got, info = self.ensure()
        self.assertEqual([(n["start_frame"], n["text"]) for n in got],
                         [(240, "A man leaves the house.")])
        self.assertEqual(info["dropped"], {"dwells on an injury": 1})

    def test_the_films_own_filtered_words_are_screened(self):
        self.says = {"d0001": "A sign reads damn the torpedoes.", "d0002": "A man leaves the house."}
        got, info = self.ensure(banned=lambda w: w == "damn")
        self.assertEqual(len(got), 1)
        self.assertEqual(info["dropped"], {"prints a filtered word": 1})

    def test_a_g_edition_asks_its_own_question_and_softens_the_answer(self):
        self.says = {"d0001": "Two characters have sex in a kitchen.",
                     "d0002": "A man leaves the house."}
        got, info = self.ensure(tier="G")
        self.assertEqual([n["text"] for n in got],
                         ["Two characters kiss in a kitchen.", "A man leaves the house."])
        with open(os.path.join(self.work, "spec.json")) as f:
            self.assertIn("G-rated version", json.load(f)["items"][0]["question"])
        got_pg, info_pg = self.ensure(tier="PG")
        self.assertEqual(info_pg["asked"], 2)                  # a PG edition asks again
        self.assertEqual(got_pg[0]["text"], "Two characters have sex in a kitchen.")

    def test_a_stopped_film_describes_nothing(self):
        stop = threading.Event()
        stop.set()
        got, info = self.ensure(abort=stop)
        self.assertEqual(got, [])
        self.assertEqual(self.asked, [])

    def test_a_frame_that_would_not_come_out_is_left_out_of_the_question(self):
        class _R(object):
            aborted, returncode, stderr = False, 1, "no"
        describe.procs.run_capture = lambda cmd, abort=None, **_kw: _R()
        got, info = self.ensure()
        self.assertEqual((got, info["asked"], self.asked), ([], 0, []))


class ModelTests(unittest.TestCase):
    """THE MODEL IS A FOLDER IN THE REPO (user-dictated 2026-12-27: "have the model itself in
    the repo, so it's a part of expurgate"), and the folder says which model it is."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_model_is_looked_for_in_the_repo(self):
        self.assertTrue(describe.MODEL_DIR.endswith(os.path.join("discretion", "worker", "describer")))

    def test_the_identity_names_the_model_its_revision_and_the_wording(self):
        d = model_folder(os.path.join(self.tmp, "m"))
        self.assertEqual(describe.identity(d), "Test-VL-1B@abcdef012345/w%d/f%d"
                         % (describe.WORDING, describe.FRAMES_PER_SPAN))

    def test_another_model_or_revision_is_another_identity(self):
        a = describe.identity(model_folder(os.path.join(self.tmp, "a")))
        b = describe.identity(model_folder(os.path.join(self.tmp, "b"), revision="ffff" * 4))
        c = describe.identity(model_folder(os.path.join(self.tmp, "c"), name="Other-VL"))
        self.assertEqual(len(set([a, b, c])), 3)

    def test_a_folder_with_no_manifest_holds_no_model_and_says_how_to_get_it(self):
        ok, why = describe.model_ready(os.path.join(self.tmp, "no-such-describer"))
        self.assertFalse(ok)
        self.assertIn("MODEL.json", why)
        self.assertIn("fetch_describer.py", why)
        self.assertIn("none/", describe.identity(os.path.join(self.tmp, "no-such-describer")))

    def test_a_whole_model_is_ready_however_many_files_its_weights_are_in(self):
        self.assertEqual(describe.model_ready(model_folder(os.path.join(self.tmp, "m"))), (True, ""))

    def test_a_missing_or_short_file_is_not_a_whole_model(self):
        """The weights are out of git: a fresh clone has the manifest and the small files only."""
        d = model_folder(os.path.join(self.tmp, "m"))
        os.remove(os.path.join(d, "model-00002-of-00002.safetensors"))
        ok, why = describe.model_ready(d)
        self.assertFalse(ok)
        self.assertIn("model-00002-of-00002.safetensors", why)
        with open(os.path.join(d, "model-00002-of-00002.safetensors"), "wb") as f:
            f.write(b"x")                                    # a download that stopped
        self.assertFalse(describe.model_ready(d)[0])

    def test_a_manifest_that_cannot_be_read_is_no_model(self):
        d = model_folder(os.path.join(self.tmp, "m"))
        for doc in ("{not json", json.dumps({"schema": 99, "name": "x", "files": [1]}),
                    json.dumps({"schema": 1, "name": "x", "files": []}), json.dumps([1, 2])):
            with open(os.path.join(d, describe.MANIFEST), "w") as f:
                f.write(doc)
            self.assertIsNone(describe.manifest(d), doc)
            self.assertFalse(describe.model_ready(d)[0], doc)

    def test_answers_from_another_model_are_not_reused(self):
        path = os.path.join(self.tmp, "describe.json")
        describe.save_answers(path, {"k": "A man walks."}, "A@1/w3/f3")
        self.assertEqual(describe.load_answers(path, "A@1/w3/f3"), {"k": "A man walks."})
        self.assertEqual(describe.load_answers(path, "B@1/w3/f3"), {})


if __name__ == "__main__":
    unittest.main()
