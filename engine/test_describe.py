"""describe.py: which stretches get a line, what the model is asked, and what may reach a frame."""

import json
import os
import shutil
import tempfile
import threading
import unittest

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it
import captions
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
    """Spans are three to five seconds, one after another (user-dictated 2026-12-27: "it
    should be sequential, a description shouldn't last more than 5 seconds")."""

    SHORT, LONG = int(describe.MIN_SECONDS * 24), int(describe.MAX_SECONDS * 24)

    def test_a_stretch_is_cut_where_the_shot_changes(self):
        shots = [[0, 96], [96, 192], [192, 288]]                # four seconds each
        self.assertEqual(describe.pieces(0, 288, shots, RATE), [(0, 96), (96, 192), (192, 288)])

    def test_a_shot_too_short_to_read_joins_its_neighbour(self):
        # 4 s, then 1 s, then 3 s: the one-second shot is not a line of its own.
        shots = [[0, 96], [96, 120], [120, 192]]
        self.assertEqual(describe.pieces(0, 192, shots, RATE), [(0, 96), (96, 192)])

    def test_a_short_first_shot_joins_the_next(self):
        self.assertEqual(describe.pieces(0, 120, [[0, 24], [24, 120]], RATE), [(0, 120)])

    def test_a_short_last_shot_joins_the_one_before(self):
        self.assertEqual(describe.pieces(0, 110, [[0, 96], [96, 110]], RATE), [(0, 110)])

    def test_no_span_is_longer_than_five_seconds(self):
        got = describe.pieces(0, 24 * 30, [], RATE)             # 30 s, one shot
        self.assertEqual(len(got), 6)
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[-1][1], 24 * 30)
        for (lo, hi), (lo2, _hi2) in zip(got, got[1:]):
            self.assertEqual(hi, lo2)                           # no gap, no overlap
        for lo, hi in got:
            self.assertLessEqual(hi - lo, self.LONG)
            self.assertGreaterEqual(hi - lo, self.SHORT)

    def test_a_shot_only_just_over_five_seconds_is_one_line_and_a_bare_moment(self):
        """5.4 s cut evenly is two spans of 2.7 s, too short to read in. The line is up for
        five seconds and the last moment carries the reason alone."""
        self.assertEqual(describe.pieces(0, 130, [], RATE), [(0, 120)])

    def test_a_stretch_shorter_than_a_span_is_one_span(self):
        self.assertEqual(describe.pieces(0, 65, [[0, 40], [40, 65]], RATE), [(0, 65)])

    def test_spans_are_in_order_never_overlap_and_never_leave_the_stretch(self):
        shots = [[k, k + 37] for k in range(0, 2000, 37)]
        got = describe.pieces(113, 1877, shots, RATE)
        self.assertEqual(got[0][0], 113)
        self.assertLessEqual(got[-1][1], 1877)
        for (lo, hi), (lo2, _hi2) in zip(got, got[1:]):
            self.assertLessEqual(hi, lo2)
            self.assertLess(lo2 - hi, 24)                       # a bare moment is under a second
        for lo, hi in got:
            self.assertGreaterEqual(hi - lo, self.SHORT)
            self.assertLessEqual(hi - lo, self.LONG)

    def test_shot_changes_outside_the_stretch_do_not_cut_it(self):
        self.assertEqual(describe.pieces(100, 200, [[0, 100], [100, 200], [200, 300]], RATE),
                         [(100, 200)])

    def test_an_unknown_rate_makes_no_pieces(self):
        self.assertEqual(describe.pieces(0, 100, [], None), [])


class SampleTests(unittest.TestCase):
    def test_frames_are_spread_inside_the_span_in_order(self):
        got = describe.sample_frames(1000, 1100)
        self.assertEqual(got, [1012, 1037, 1062, 1087])
        self.assertEqual(len(got), describe.FRAMES_PER_SPAN)

    def test_a_tiny_span_does_not_repeat_a_frame(self):
        self.assertEqual(describe.sample_frames(5, 6), [5])


class ReasonTests(unittest.TestCase):
    def test_the_reason_is_what_the_caption_would_call_it(self):
        t = [track("m1", 0, 100)]
        m = [moment("m1", "Graphic Violence")]
        self.assertEqual(describe.reasons_at(50, t, m), ["graphic violence"])

    def test_a_gesture_is_named_to_the_model_as_one_and_is_screened_like_a_body_reason(self):
        """Until 2026-12-27 the model was told Drive's restaurant conversation "contains a sex
        scene". It is still filed under Sex, so a child in the sentence still drops it."""
        import vidangel
        t = [track("m1", 0, 100)]
        m = [moment("m1", vidangel.GESTURE_LABEL, "nudity")]
        self.assertEqual(describe.reasons_at(50, t, m), ["a crude gesture"])
        self.assertIn("a crude gesture", describe.BODY_REASONS)
        self.assertIn("because it contains a crude gesture",
                      describe.question(["a crude gesture"], frames=4))

    def test_sexual_content_is_named_to_the_model_as_that_and_screened_like_a_body_reason(self):
        """Told "it contains a sex scene" of a bar conversation (Pulp Fiction 24:29, leaf
        36), the model is asked to find one."""
        import vidangel
        t = [track("m1", 0, 100)]
        m = [moment("m1", vidangel.CONTENT_LABEL, "nudity")]
        self.assertEqual(describe.reasons_at(50, t, m), ["sexual content"])
        self.assertIn("sexual content", describe.BODY_REASONS)
        self.assertIn("because it contains sexual content",
                      describe.question(["sexual content"], frames=4))

    def test_an_assault_is_asked_about_as_before_and_never_gently(self):
        """The model is asked what it was asked before the scene had its own label, so what it
        already said of it is kept. G's gentle question ("say only that they kiss") is never
        asked of it, and an answer it already gave is never read."""
        import vidangel
        t = [track("m1", 0, 100)]
        m = [moment("m1", vidangel.ASSAULT_LABEL, "nudity")]
        why = describe.reasons_at(50, t, m)
        self.assertEqual(why, ["a sexual assault"])
        self.assertIn(why[0], describe.BODY_REASONS)
        for tier in ("G", "PG", "PG-13"):
            self.assertEqual(describe.question(why, 4, tier, 9),
                             describe.question(["a sex scene"], 4, tier, 9))
            self.assertEqual(describe.question(["sexual content", "a sexual assault"], 4, tier),
                             describe.question(["sexual content", "a sex scene"], 4, tier))
        self.assertEqual(describe.question(["a sex scene", "a sexual assault"], 4),
                         describe.question(["a sex scene"], 4), "named once")
        raw = "A man lies on top of a woman in bed."
        self.assertTrue(describe.wants_gentle({"reasons": ["a sex scene"]}, raw, tier="G"))
        self.assertFalse(describe.wants_gentle({"reasons": why}, raw, tier="G"))
        self.assertFalse(describe.wants_gentle({"reasons": ["sexual content"] + why}, raw,
                                               tier="G"))

    def test_an_assault_is_never_told_as_love(self):
        """G's own softening makes "They are having sex" "They kiss", and the model, told only
        "a sex scene", may say either itself. Over an assault no level shows that."""
        why = ["sexual content", "a sexual assault"]
        for raw in ("Two men are having sex in a basement.", "A man kisses another man on a chair.",
                    "Two men make love in a dark room.", "Two men share an intimate moment."):
            for tier in ("G", "PG", "PG-13", None):
                self.assertEqual(describe.clean(raw, why, tier=tier)[0], None, (raw, tier))
        self.assertEqual(describe.clean("Two men are having sex in a basement.", why)[1],
                         "tells an assault as love")
        self.assertEqual(describe.clean("Two people are having sex.", ["a sex scene"], tier="G"),
                         ("Two people kiss.", ""))
        self.assertEqual(describe.clean("A man is held down over a bench.", why, tier="PG")[0],
                         "A man is held down over a bench.")

    def test_immodesty_is_named_to_the_model_as_that_and_screened_like_a_body_reason(self):
        import vidangel
        t = [track("m1", 0, 100)]
        m = [moment("m1", vidangel.IMMODESTY_LABEL, "nudity")]
        self.assertEqual(describe.reasons_at(50, t, m), ["immodesty"])
        self.assertIn("immodesty", describe.BODY_REASONS)

    def test_a_scene_with_no_heading_is_put_to_the_model_without_a_reason(self):
        """"Because it contains a disturbing scene" tells the model nothing and invites a
        guess. It is asked what happens, as for a scene with no reason at all, and its
        answer is screened like any other."""
        import captions
        import vidangel
        t = [track("m1", 0, 100)]
        m = [moment("m1", vidangel.UNNAMED_LABEL, "violence")]
        self.assertEqual(describe.reasons_at(50, t, m), [captions.UNNAMED_WORDS])
        q = describe.question([captions.UNNAMED_WORDS], frames=4)
        self.assertNotIn("because it contains", q)
        self.assertNotIn("disturbing", q)
        self.assertIn("The viewer has chosen not to see this scene.", q)
        self.assertFalse(describe.violent([captions.UNNAMED_WORDS]))
        both = describe.question([captions.UNNAMED_WORDS, "graphic violence"], frames=4)
        self.assertIn("because it contains graphic violence.", both)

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

    def test_the_first_line_comes_in_once_the_reason_has_been_read(self):
        """The reason is new where a black stretch begins and is read first: the first
        sentence starts when it has been, and that time is not the sentence's."""
        t = [track("m1", 0, 720)]
        got = describe.plan(t, [moment("m1", "Graphic Violence")], [], RATE)
        wait = describe.captions.read_seconds(len("Graphic violence \u2014 picture blacked out"))
        self.assertEqual(got[0]["start_frame"], 73)
        self.assertGreaterEqual(got[0]["start_frame"] / 24.0, wait)
        self.assertLess((got[0]["start_frame"] - 1) / 24.0, wait)
        self.assertEqual([s["lead"] for s in got], [0] * len(got))
        self.assertEqual(got[-1]["end_frame"], 720)
        for a, b in zip(got, got[1:]):
            self.assertEqual(a["end_frame"], b["start_frame"])
        for s in got:
            up = (s["end_frame"] - s["start_frame"]) / 24.0
            self.assertLessEqual(up, describe.MAX_SECONDS)
            self.assertGreaterEqual(up, describe.MIN_SECONDS)

    def test_a_span_asks_for_as_many_words_as_its_time_can_be_read_in(self):
        t = [track("m1", 0, 289)]                               # the reason, then 4 s, then 5 s
        got = describe.plan(t, [moment("m1", "Graphic Violence")], [[0, 169], [169, 289]], RATE)
        self.assertEqual([(s["start_frame"], s["end_frame"]) for s in got], [(73, 169), (169, 289)])
        self.assertEqual(got[0]["words"], describe.words_for(4.0))
        self.assertEqual(got[0]["words"], 8)
        self.assertEqual(got[1]["words"], describe.words_for(5.0))
        self.assertEqual(got[1]["words"], 11)                   # the most a five-second line is asked

    def test_words_for(self):
        self.assertEqual(describe.words_for(12.0), describe.MAX_WORDS)
        self.assertEqual(describe.words_for(4.0), 8)            # 52 characters
        self.assertEqual(describe.words_for(7.0, 38), 8)        # 4 s left after the reason
        self.assertEqual(describe.words_for(1.0), describe.MIN_ASK_WORDS)
        self.assertEqual(describe.words_for(5.5, 51), describe.MIN_ASK_WORDS)

    def test_two_filters_at_once_are_one_line_and_it_is_read_first(self):
        t = [track("m1", 0, 480), track("m2", 0, 480)]
        ms = [moment("m1", "Graphic Violence"), moment("m2", "Sex", "sexual")]
        lines = describe.captions.lines_for(t, ms, RATE)
        self.assertEqual(len(set(lines.values())), 1)
        self.assertEqual(describe.lead_chars(0, t, lines), len(lines["m1"]))
        self.assertEqual(describe.lead_chars(480, t, lines), 0)

    def test_each_span_carries_its_frames_and_reason(self):
        t = [track("m1", 0, 240)]
        got = describe.plan(t, [moment("m1", "Graphic Violence")], [], RATE)
        self.assertEqual([s["id"] for s in got], ["d0001", "d0002"])
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (73, 156))
        self.assertEqual((got[1]["start_frame"], got[1]["end_frame"]), (156, 240))
        self.assertEqual(got[0]["frames"], describe.sample_frames(73, 156))
        self.assertEqual(len(got[0]["frames"]), describe.FRAMES_PER_SPAN)
        self.assertNotIn("scene", got[0])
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


class ReasonAtGTests(unittest.TestCase):
    """The sentence waits for the reason the EDITION shows. At G a sex scene's reason is "A
    kissing scene ..." (captions.SOFT_SUBJECTS), four letters longer than every other level's."""

    def test_the_first_span_waits_for_the_g_reason(self):
        t = [track("m1", 0, 480)]
        m = [dict(moment("m1", "Sex", "nudity"), decision="blackout+mute")]
        usual = describe.plan(t, m, None, 24)
        soft = describe.plan(t, m, None, 24, tier="G")
        line = captions.lines_for(t, m, 24)["m1"]
        g_line = captions.lines_for(t, m, 24, tier="G")["m1"]
        self.assertEqual(len(g_line) - len(line), 4)
        wait = lambda text: int(-(-captions.read_seconds(len(text)) * 24 // 1))
        self.assertEqual(usual[0]["start_frame"], wait(line))
        self.assertEqual(soft[0]["start_frame"], wait(g_line))
        self.assertGreater(soft[0]["start_frame"], usual[0]["start_frame"])
        # what the model is asked about the scene is the truth at every level
        self.assertEqual(soft[0]["reasons"], usual[0]["reasons"])
        self.assertEqual(usual[0]["reasons"], ["a sex scene"])


class QuestionTests(unittest.TestCase):

    def test_every_question_asks_for_a_whole_sentence(self):
        """MEASURED 2026-12-28: 56 of the 459 lines two editions show open like a headline
        ("Man approaches woman in hallway."), most of them in short spans, where the model
        is asked for few words and saves them on articles. Asked for a complete sentence
        with its articles, Drive's 130 spans at PG gave none (12 before) and no bare noun
        inside a line (7 before), at 8.3 words a line for 7.9."""
        for reasons in (["a sex scene"], ["graphic violence"], ["nudity"], ["kissing"], [], None):
            for tier in ("G", "PG", "PG-13", None):
                for frames in (1, 4):
                    q = describe.question(reasons, frames, tier, 9)
                    self.assertTrue(q.endswith(describe.FULL_SENTENCE), (reasons, tier))
                    self.assertEqual(q.count(describe.FULL_SENTENCE), 1)
        self.assertIn("complete sentence", describe.FULL_SENTENCE)
        self.assertIn("never a headline", describe.FULL_SENTENCE)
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
            self.assertIn("because it contains %s." % describe.ASKED_AS.get(r, r), q)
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


class YoungTests(unittest.TestCase):
    """Decided 2026-12-29: somebody young in a scene of a body, and nothing the model says of it is shown."""

    def test_the_whole_answer_is_asked_not_its_first_sentence(self):
        for raw, why in (("Two people sit on a couch. The teenage girl leans on the man.", ["a sex scene"]),
                         ("A person opens a door. A boy is in a bathtub.", ["graphic violence"]),
                         ("A teenage couple stands in a hall.", ["kissing"])):
            for tier in ("PG-13", "PG", "G"):
                self.assertEqual(describe.clean(raw, why, tier=tier), (None, "names a child"), raw)
        self.assertEqual(describe.clean("A man runs down a road. A boy follows him.", ["graphic violence"], tier="PG")[0], "A man runs down a road.")

    def test_words_for_somebody_young(self):
        for one in ("a teenage", "teenaged friends", "an underage guest", "two minors", "infants", "a toddler", "a preteen", "adolescents", "his son",
                    "her daughter", "a student", "a 15-year-old", "a sixteen year old", "high school friends"):
            self.assertTrue(describe.names_young("There is %s." % one), one)
        for one in ("a man", "a sonnet", "a 25-year-old", "a miner", "a woman and her husband"):
            self.assertFalse(describe.names_young("There is %s." % one), one)

    def test_no_picture_of_such_a_black_screen_is_read(self):
        tracks = [{"id": "m1", "start_frame": 0, "end_frame": 480}, {"id": "m2", "start_frame": 960, "end_frame": 1440}]
        moments = [{"id": "m1", "category": "nudity", "label": "Sex", "start_frame": 0, "end_frame": 480},
                   {"id": "m2", "category": "violence", "label": "Graphic Violence", "start_frame": 960, "end_frame": 1440}]
        self.assertEqual(set(s["stretch"] for s in describe.plan(tracks, moments, [[0, 1440]], "24/1")), {0, 960})
        spans = describe.plan(tracks, moments, [[0, 1440]], "24/1", young=[(0, 480)])
        self.assertEqual(set(s["stretch"] for s in spans), {960})
        self.assertTrue(all(f >= 960 for s in spans for f in s["frames"]))

    def test_a_girl_in_one_answer_silences_the_model_on_that_black_screen(self):
        def span(n, a, stretch, why):
            return {"id": "d%04d" % n, "start_frame": a, "end_frame": a + 96, "frames": [a + 8, a + 40], "reasons": [why], "lead": 0, "words": 12, "stretch": stretch}
        spans = [span(1, 0, 0, "a sex scene"), span(2, 96, 0, "a sex scene"), span(3, 480, 480, "a sex scene")]
        answers = dict((describe.answer_key(s, "PG"), t) for s, t in zip(spans, (
            "A woman sits on a couch.", "A teenage girl looks out of a window.", "A man opens a door.")))
        shown, dropped = describe.notes(spans, answers, tier="PG", rate="24/1")
        self.assertEqual([n["text"] for n in shown], ["A man opens a door."])
        self.assertEqual(dropped, {"names a child": 2})
        # In a scene that is about no body a child may be named, and costs nothing.
        for s in spans:
            s["reasons"] = ["graphic violence"]
        answers = dict((describe.answer_key(s, "PG"), t) for s, t in zip(spans, (
            "A woman sits on a couch.", "A teenage girl looks out of a window.", "A man opens a door.")))
        self.assertEqual(len(describe.notes(spans, answers, tier="PG", rate="24/1")[0]), 3)


class SoftTests(unittest.TestCase):
    """AT G (user-dictated 2026-12-27: "if the setting is set to 'g' then don't say they had
    sex, say they kissed, lying is okay or revising the statement if the plot is still
    maintained")."""

    def test_only_g_is_softened(self):
        self.assertTrue(describe.soft("G"))
        for tier in ("PG", "PG-13", None, ""):
            self.assertFalse(describe.soft(tier))

    def test_the_g_question_asks_for_a_childs_words(self):
        q = describe.question(["a sex scene"], 3, "G", gentle=True)
        self.assertIn("G-rated version", q)
        self.assertIn("say only that they kiss or are together", q)
        self.assertIn("Never mention sex, nudity, blood, drugs or alcohol", q)
        self.assertNotIn("parents' guide", q)
        self.assertNotEqual(q, describe.question(["a sex scene"], 3, "PG"))
        # and it is G's alone, and only when asked for: every edition's FIRST question is the
        # plain one (PlainFirstTests)
        self.assertEqual(describe.question(["a sex scene"], 3, "PG", gentle=True),
                         describe.question(["a sex scene"], 3, "PG"))
        self.assertEqual(describe.question(["a sex scene"], 3, "G"),
                         describe.question(["a sex scene"], 3, "PG"))
        self.assertEqual(describe.question(["a sex scene"], 3, "PG"),
                         describe.question(["a sex scene"], 3))

    def test_they_had_sex_reads_they_kissed(self):
        for raw, want in (
                ("Two characters have sex in a motel room.", "Two people kiss in a motel room."),
                ("A man and a woman are having sex.", "A man and a woman kiss."),
                ("A man has sex with a woman in a car.", "A man kisses a woman in a car."),
                ("A couple is making love on a beach.", "A couple kiss on a beach."),
                ("A man sleeps with his neighbour's wife.", "A man kisses his neighbour's wife."),
                ("The two had sex after the party.", "The two kissed after the party.")):
            self.assertEqual(describe.clean(raw, ["a sex scene"], tier="G"), (want, ""), raw)

    def test_at_pg_the_same_sentence_is_left_as_it_was_said(self):
        raw = "Two people have sex in a motel room."
        self.assertEqual(describe.clean(raw, ["a sex scene"], tier="PG"), (raw, ""))

    def test_what_cannot_be_reworded_is_not_shown_at_g(self):
        for raw in ("A naked man runs down a hotel corridor.",
                    "There is blood on the floor of a kitchen.",
                    "A man talks to a stripper in a dressing room.",
                    "A man and a woman lie in bed."):
            self.assertEqual(describe.clean(raw, ["nudity"], tier="G"),
                             (None, "not for a G edition"), raw)

    def test_blood_that_is_someones_state_is_reworded_not_dropped(self):
        """Toned down, not left out (user, 2026-12-27: "any time there is violence the
        description should explain what it is")."""
        raw = "A man with blood on his face looks at himself in a mirror."
        self.assertEqual(describe.clean(raw, ["graphic violence"], tier="G"),
                         ("A man, hurt, looks at himself in a mirror.", ""))

    def test_the_plot_still_follows_at_g(self):
        for raw in ("A man is hurt in a fight in a car park.",
                    "Two men argue and one of them leaves.",
                    "A man and a woman kiss in a lift."):
            self.assertEqual(describe.clean(raw, ["graphic violence"], tier="G"), (raw, ""))

    def test_the_gentle_answer_is_never_another_questions(self):
        span = {"frames": [1, 2, 3], "reasons": ["a sex scene"]}
        self.assertNotEqual(describe.answer_key(span, "G", gentle=True),
                            describe.answer_key(span, "PG"))
        self.assertEqual(describe.answer_key(span, "G"), describe.answer_key(span, "PG"))
        self.assertEqual(describe.answer_key(span, "PG"), describe.answer_key(span))

    def test_the_tier_reaches_the_worker_and_the_screen(self):
        sp = [{"id": "d0001", "start_frame": 0, "end_frame": 240, "frames": [1, 2, 3],
               "reasons": ["a sex scene"]}]
        spec = describe.worker_spec(sp, {"d0001": ["/a.jpg"]}, "/m", tier="G", gentle=True)
        self.assertIn("G-rated version", spec["items"][0]["question"])
        self.assertNotIn("G-rated", describe.worker_spec(sp, {"d0001": ["/a.jpg"]}, "/m",
                                                         tier="G")["items"][0]["question"])
        answers = {describe.answer_key(sp[0], "G"): "Two characters have sex in a motel room."}
        got, dropped = describe.notes(sp, answers, tier="G")
        self.assertEqual([n["text"] for n in got], ["Two people kiss in a motel room."])
        # the same answer, as a PG edition shows it
        self.assertEqual([n["text"] for n in describe.notes(sp, answers, tier="PG")[0]],
                         ["Two people have sex in a motel room."])


class DrugTests(unittest.TestCase):
    """A drug scene's line. VidAngel's "Drugs & Alcohol" had no filter until 2026-12-28
    (MEASURED on Pulp Fiction: 7 tags left in at every tier). Its line says what happened as
    plainly as any other, and a G edition names no drug and no drink."""

    D = ["drug or alcohol use"]

    def test_it_is_asked_what_happens_not_who_is_hurt(self):
        q = describe.question(self.D, 4, "PG")
        self.assertIn("because it contains drug or alcohol use", q)
        self.assertIn("who does what", q)
        self.assertNotIn("attacked", q)
        self.assertFalse(describe.violent(self.D))

    def test_at_g_a_line_that_names_a_drug_or_a_drink_is_not_shown(self):
        for raw in ("A woman snorts cocaine in a restroom.",
                    "A man injects heroin into his arm.",
                    "A man prepares a syringe at a table.",
                    "Two men share a joint in a parked car.",
                    "A woman overdoses on a sofa.",
                    "A man pours whiskey at a bar.",
                    "A drunk man shouts at a waiter.",
                    "A woman takes drugs in a restroom."):
            self.assertEqual(describe.clean(raw, self.D, tier="G"),
                             (None, "not for a G edition"), raw)

    def test_above_g_it_is_said_as_it_happened(self):
        for raw in ("A woman snorts a powder in a restroom.",
                    "A man injects a drug into his arm."):
            for tier in ("PG", "PG-13"):
                self.assertEqual(describe.clean(raw, self.D, tier=tier), (raw, ""), (raw, tier))

    def test_the_plot_still_follows_at_g(self):
        raw = "A woman collapses on a sofa and a man carries her out."
        self.assertEqual(describe.clean(raw, self.D, tier="G"), (raw, ""))

    def test_the_wording_is_a_new_one(self):
        """Nothing worded before the G list knew a drug is reused."""
        self.assertGreaterEqual(describe.WORDING, 10)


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
                ("Two people have sex in a motel room.", ["a sex scene"]),
                ("A man and a woman are kissing on a sofa.", ["kissing"]),
                ("A naked man runs down a hotel corridor.", ["nudity"]),
                ("A man with blood on his face looks at himself in a mirror.", ["graphic violence"]),
                ("A wounded man is carried into a house and laid on a table.", ["graphic violence"]),
                ("A man is shot in the back seat of a car.", ["graphic violence"]),
                ("A woman overdoses and is given an injection.", ["medical"]),
                ("A man walks along a rain-soaked street.", ["violence"])):
            self.assertEqual(describe.clean(raw, reasons), (raw, ""), raw)

    def test_how_somebody_sitting_there_is_dressed_is_not_what_happens(self):
        """The reason above says "Nudity" already. Somebody naked who does something is what
        happened, and is said (the test before this one)."""
        for raw, want in (
                ("A woman sits nude in a costume shop.", "A woman sits in a costume shop."),
                ("A man stands naked by a window.", "A man stands by a window."),
                ("Two men in a yard are attacked by two shirtless men.",
                 "Two men in a yard are attacked by two men.")):
            self.assertEqual(describe.clean(raw, ["nudity"]), (want, ""), raw)
        # A child is asked for before a word of it goes.
        self.no("A boy stands naked in a yard.", "names a child", ["graphic violence"])

    def test_sex_is_a_word_for_pg13_alone(self):
        """It is on the word list, so no level could print it. PG says "make love", G "kiss"."""
        banned = lambda w: w in ("sex", "damn")  # noqa: E731
        raw = "A man and a woman have sex."
        self.assertEqual(describe.clean(raw, ["a sex scene"], banned, tier="PG-13"), (raw, ""))
        self.assertEqual(describe.clean(raw, ["a sex scene"], banned, tier="PG"), (None, "prints a filtered word"))
        self.assertEqual(describe.clean(raw, ["a sex scene"], banned, tier="G")[0], "A man and a woman kiss.")
        self.assertEqual(describe.clean("A man says damn in a car.", [], banned, tier="PG-13"),
                         (None, "prints a filtered word"))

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


class WordingIsASettingTests(unittest.TestCase):
    """What an edition mutes and how plainly it tells are two settings (plan.setting, plan.wording)."""

    class List(object):
        def match(self, word):
            return {"sex": ("sexual", 2, "sex"), "sexual": ("sexual", 2, "sex"), "sexually": ("sexual", 2, "sex"), "darn": ("crude", 1, "darn")}.get(word.lower())

    def test_exact_wording_prints_no_word_this_edition_mutes(self):
        for tier, mutes, raw, want in (
                ("PG-13", None, "A man and a woman have sex.", "A man and a woman have sex."),
                ("PG", None, "A man and a woman have sex.", "A man and a woman make love."),
                ("G", None, "A man and a woman have sex.", "A man and a woman make love."),
                ("PG-13", ["strong"], "A man and a woman have sex.", "A man and a woman make love."),      # moved by hand
                ("PG", ["god"], "A man and a woman have sex.", "A man and a woman have sex."),
                ("G", None, "A man opens a door.", "A man opens a door.")):
            banned = describe.banned_by(self.List(), tier, mutes)
            self.assertEqual(describe.clean(raw, ["a sex scene"], banned, tier="PG-13")[0], want, (tier, mutes))
        banned = describe.banned_by(self.List(), "PG-13")           # any other word of the list is never printed
        self.assertEqual(describe.clean("A man says darn.", ["violence"], banned, tier="PG-13"), (None, "prints a filtered word"))

    def test_what_is_muted_is_the_levels_own_where_nobody_moved_it(self):
        self.assertEqual([len(describe.words_muted(t)) for t in ("G", "PG", "PG-13", "g", None, "R")], [4, 2, 0, 4, 2, 2])
        self.assertEqual(describe.words_muted("G", []), frozenset())
        self.assertEqual(describe.words_muted("PG-13", ["mild", 3]), frozenset(["mild"]))
        self.assertEqual(describe.words_muted("G", "mild"), describe.words_muted("G"))      # no list is no answer

    def test_the_kinds_of_words_are_those_the_word_list_mutes_at_a_level(self):
        """WORDS_MUTED against lexicon.TIERS: "strong" and "god" go at PG, everything at G, and "sex" is said at PG-13."""
        import lexicon
        lx = lexicon.Lexicon()
        import plan
        for tier in ("G", "PG", "PG-13"):
            self.assertEqual(set(describe.WORDS_MUTED[tier]), set(
                k for k in ("strong", "mild", "god", "childish") if plan.setting({}, tier, k)), tier)
            muted = bool(lx.flagged([{"text": "sex"}], tier))
            self.assertEqual(describe.banned_by(lx, tier)("sex") == describe.MUTED, muted, tier)

    def test_the_reason_line_has_no_muted_word_more_than_pg_has(self):
        m = {"id": "m1", "category": "nudity", "label": "Sexual assault", "decision": "blackout", "start_frame": 0, "end_frame": 480}
        t = [{"id": "m1", "start_frame": 0, "end_frame": 480}]
        for tier, mutes, wording, want in (("PG-13", None, "PG-13", "A sexual assault"), ("G", None, "PG-13", "An assault"), ("G", None, "G", "An attack"),
                                           ("PG-13", None, "G", "An attack"), ("PG-13", ["strong"], "PG-13", "An assault")):
            level = describe.reason_level(wording, describe.banned_by(self.List(), tier, mutes))
            self.assertTrue(captions.lines_for(t, [m], "24/1", tier=level)["m1"].startswith(want), (tier, mutes, wording))
        self.assertEqual(describe.reason_level("PG-13"), "PG-13")


class NoteTests(unittest.TestCase):
    FIGHT = "Two men are fighting in a kitchen."

    def test_a_span_with_a_clean_answer_becomes_a_note(self):
        sp = self.timed([4, 4, 4])
        got, dropped = describe.notes(sp, self.say(sp, self.FIGHT, "Blood splatters across the wall.",
                                                   "A man walks out of the room."), rate=RATE)
        self.assertEqual([(n["start_frame"], n["end_frame"], n["text"]) for n in got],
                         [(0, 96, self.FIGHT), (192, 288, "A man walks out of the room.")])
        self.assertEqual(dropped, {"dwells on an injury": 1})

    def test_a_line_is_not_shown_again_while_it_would_only_repeat(self):
        """User-dictated 2026-12-27: "it should be sequential, a description shouldn't last
        more than 5 seconds". Before that day three spans saying one thing were ONE line for
        as long as all three lasted. Now it is up for its own span and the reason is alone
        until there is something new to say."""
        sp = self.timed([4, 4, 4, 4])
        got, dropped = describe.notes(sp, self.say(sp, self.FIGHT, self.FIGHT, self.FIGHT,
                                                   "A man walks out of the room."), rate=RATE)
        self.assertEqual([(n["start_frame"], n["end_frame"], n["text"]) for n in got],
                         [(0, 96, self.FIGHT), (288, 384, "A man walks out of the room.")])
        self.assertEqual(dropped, {"says nothing new": 2})

    ARMS = "A man stands with arms crossed, watching another man."
    MIRROR = "A man stands in a bathroom, looking at his reflection."

    def test_a_scene_cut_between_two_shots_says_each_once(self):
        """MEASURED 2026-12-28 on Drive (0:43:36 to 0:44:47): a scene cut back and forth
        between two shots, and its black screen read A, B, A, B for twelve lines, each a
        word or two off the one two lines back. Only the line DIRECTLY before was compared,
        and only letter for letter."""
        sp = self.timed([4.5, 4.5, 5, 5, 5, 4, 4])
        got, dropped = describe.notes(sp, self.say(
            sp, self.ARMS, self.MIRROR,
            "A man stands with arms crossed, watching another person.", self.MIRROR,
            "A man stands with arms crossed, watching another person.",
            "A man stands in a bathroom.", "A man opens a door and leaves."), rate=RATE)
        self.assertEqual([n["text"] for n in got],
                         [self.ARMS, self.MIRROR, "A man opens a door and leaves."])
        self.assertEqual(dropped, {"says nothing new": 4})

    def test_a_line_with_one_new_thing_in_it_is_shown(self):
        sp = self.timed([4, 4, 4, 4])
        lines = ["A man points a gun at a woman.", "A man shoots a woman with a gun.",
                 "A man lies on the floor of a hallway.",
                 "A man lies on the floor as another walks toward him."]
        got, dropped = describe.notes(sp, self.say(sp, *lines), rate=RATE)
        self.assertEqual([n["text"] for n in got], lines)
        self.assertEqual(dropped, {})

    def test_who_does_it_to_whom_is_news(self):
        sp = self.timed([4, 4])
        lines = ["A man pushes a woman into a car.", "A woman pushes a man into a car."]
        got, _d = describe.notes(sp, self.say(sp, *lines), rate=RATE)
        self.assertEqual([n["text"] for n in got], lines)

    def test_it_is_said_again_once_it_has_been_a_while(self):
        """A black screen can run for minutes, and going back to where things were is news
        by then."""
        n = int(describe.REPEAT_SECONDS // 5) + 1
        sp = self.timed([5] * (n + 1))
        got, dropped = describe.notes(sp, self.say(sp, self.FIGHT, *([None] * (n - 1) + [self.FIGHT])),
                                      rate=RATE)
        self.assertEqual([n_["start_frame"] for n_ in got], [0, n * 120])
        self.assertEqual(dropped, {"not described": n - 1})

    def test_a_span_nothing_was_shown_in_does_not_make_the_line_new(self):
        """Until 2026-12-28 it did: the same sentence came back after four seconds of the
        reason alone."""
        sp = self.timed([4, 4, 4])
        got, dropped = describe.notes(sp, self.say(sp, self.FIGHT, None, self.FIGHT), rate=RATE)
        self.assertEqual([n["start_frame"] for n in got], [0])
        self.assertEqual(dropped, {"not described": 1, "says nothing new": 1})

    def test_a_gap_between_spans_of_one_black_screen_forgets_nothing(self):
        """MEASURED 2026-12-28 on Drive: 7 places where two spans of ONE black screen do not
        touch (a shot too short for a line lies between them), and the memory was kept only
        while spans touched. 0:43:33 to 0:44:47 said "A man stands in a bathroom, looking at
        his reflection." at 0:43:40, 0:43:51 and 0:44:07, each just after such a gap. A span
        knows its black screen now (plan's "stretch"), and the memory lasts as long as that."""
        a = self.timed([5, 5])
        b = self.timed([5], starts=a[-1]["end_frame"] + 22)       # 0.9 s later, same screen
        sp = [dict(x, stretch=0) for x in a] + [dict(b[0], id="d0003", stretch=0)]
        got, dropped = describe.notes(sp, self.say(sp, self.MIRROR, self.ARMS, self.MIRROR),
                                      rate=RATE)
        self.assertEqual([n["id"] for n in got], ["d0001", "d0002"])
        self.assertEqual(dropped, {"says nothing new": 1})
        # the same spans in another black screen are read from nothing
        sp[2]["stretch"] = sp[2]["start_frame"]
        got, dropped = describe.notes(sp, self.say(sp, self.MIRROR, self.ARMS, self.MIRROR),
                                      rate=RATE)
        self.assertEqual(len(got), 3)

    def test_a_span_carries_the_black_screen_it_is_in(self):
        t = [track("m1", 100, 580), track("m2", 2000, 2400)]
        m = [moment("m1", "Graphic Violence"), moment("m2", "Graphic Violence")]
        spans = describe.plan(t, m, None, 24)
        self.assertEqual(sorted(set(s["stretch"] for s in spans)), [100, 2000])
        self.assertTrue(all(s["stretch"] <= s["start_frame"] for s in spans))
        # and it is no part of what the model is asked: an answer made before is still found
        s0 = spans[0]
        self.assertEqual(describe.answer_key(s0),
                         describe.answer_key(dict((k, v) for k, v in s0.items() if k != "stretch")))

    def test_a_guess_at_a_mood_is_not_news(self):
        """MEASURED 2026-12-28 on Drive's last scene (1:33:51 to 1:34:30): seven lines in
        forty seconds said a man looks up, each with another reading of his face ("seemingly
        calm and contemplative", "seemingly lost in thought", "seemingly in thought or
        contemplation"). The question says never guess; a guess the model makes anyway is
        shown the first time and is no reason to say the same thing again."""
        new = describe.nothing_new
        first = "A man looks up, gazing at the sky."
        self.assertTrue(new("A man looks up, seemingly calm and contemplative.", first))
        self.assertTrue(new("A man looks upward, seemingly lost in thought.", first))
        self.assertTrue(new("A man looks upward, apparently in thought or contemplation.", first))
        self.assertTrue(new("A man looks around a room, appearing tense.",
                            "A man looks around a room."))
        # what stands after the guess is still read
        self.assertFalse(new("A man looks up, seemingly calm, inside a vehicle.", first))
        # and a line is never a repeat of less than it shows
        self.assertFalse(new("A man looks upward while seated in a vehicle.", first))
        self.assertFalse(new("A man closes his eyes while looking upward.", first))
        self.assertFalse(new("A man looks down, seemingly calm.", first))
        # the first time, the line is shown whole
        sp = self.timed([5, 5, 5])
        got, dropped = describe.notes(
            sp, self.say(sp, "A woman looks upward, appearing shocked or distressed.",
                         "A woman looks up, seemingly afraid.",
                         "A woman looks upwards."), rate=RATE)
        self.assertEqual([n["text"] for n in got],
                         ["A woman looks upward, appearing shocked or distressed."])
        self.assertEqual(dropped, {"says nothing new": 2})

    def test_another_black_screen_starts_from_nothing(self):
        a = self.timed([4])
        b = self.timed([4], starts=1000)
        sp = a + [dict(b[0], id="d0002")]
        got, dropped = describe.notes(sp, self.say(sp, self.FIGHT, self.FIGHT), rate=RATE)
        self.assertEqual([n["start_frame"] for n in got], [0, 1000])
        self.assertEqual(dropped, {})

    def test_nothing_new_reads_what_is_said_not_how(self):
        new = describe.nothing_new
        self.assertTrue(new("A man stands in a bathroom.", self.MIRROR))
        self.assertTrue(new("A man is standing with his arms crossed, watching someone.", self.ARMS))
        self.assertTrue(new("Men stand in a bathroom.", "Men stand in a bathroom, talking."))
        # something it did not say
        self.assertFalse(new(self.MIRROR, "A man stands in a bathroom."))
        self.assertFalse(new("A woman stands in a bathroom.", self.MIRROR))
        self.assertFalse(new("A man looks down.", "A man looks up."))
        # the same words the other way round
        self.assertFalse(new("A woman pushes a man.", "A man pushes a woman."))
        # one word of the earlier line may stand between two of its words
        self.assertTrue(new("Three men stand outside a car, one inside.",
                            "Three men stand outside a car, looking inside."))
        # more, and the subject has somebody else's verb (Pulp Fiction 1:35:39)
        self.assertFalse(new("A man runs toward a person.",
                             "A man walks across a street as others run."))
        # a whole clause of the earlier line, wherever it stands in it
        self.assertTrue(new("A man holds a gun.", "A woman screams as a man holds a gun."))
        # nothing to compare is never a repeat
        self.assertFalse(new("", self.MIRROR))
        self.assertFalse(new("The other one.", self.MIRROR))

    def test_a_line_that_was_not_shown_is_not_what_the_next_one_repeats(self):
        long_ = "A man with a hammer threatens another man in a room."
        sp = self.timed([2, 5])
        got, dropped = describe.notes(sp, self.say(sp, long_, long_), rate=RATE)
        self.assertEqual([(n["start_frame"], n["text"]) for n in got], [(48, long_)])
        self.assertEqual(dropped, {"no time to read": 1})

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

    def test_what_else_is_read_in_a_span_counts_against_its_line(self):
        """The film's own captions in a muted scene are in a span's lead (plan's `busy`):
        they are read first, and the sentence has what is left of the span."""
        line = "A man is attacked in a lift while the driver looks on."     # 4.1 s to read
        sp = self.timed([5])
        self.assertEqual(describe.notes(sp, self.say(sp, line), rate=RATE)[0][0]["text"], line)
        sp = self.timed([5], lead=30)                       # two and a half seconds of dialogue
        self.assertEqual(describe.notes(sp, self.say(sp, line), rate=RATE)[0][0]["text"],
                         "A man is attacked in a lift.")
        sp = self.timed([5], lead=60)                       # four and a half
        got, dropped = describe.notes(sp, self.say(sp, line), rate=RATE)
        self.assertEqual((got, dropped), ([], {"no time to read": 1}))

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

    def test_a_line_never_takes_the_time_of_the_span_after_it(self):
        """It did until 2026-12-27, and a sentence stayed up for 16 s. A line that cannot be
        read in its own span is not shown, and the span after it says its own."""
        sp = self.timed([2, 4])
        long_ = "A man with a hammer threatens another man in a room full of mirrors."
        got, dropped = describe.notes(sp, self.say(sp, long_, "Somebody paints the room."),
                                      rate=RATE)
        self.assertEqual([(n["start_frame"], n["end_frame"], n["text"]) for n in got],
                         [(48, 144, "Somebody paints the room.")])
        self.assertEqual(dropped, {"no time to read": 1})

    def test_it_never_takes_time_from_another_black_stretch(self):
        a = self.timed([2.0])
        b = self.timed([10.0], starts=1000)
        long_ = "A man with a hammer threatens another man in a room full of mirrors."
        got, dropped = describe.notes(a + [dict(b[0], id="d0002")],
                                      self.say(a + b, long_, "Somebody paints the room."),
                                      rate=RATE)
        self.assertEqual([n["text"] for n in got], ["Somebody paints the room."])
        self.assertEqual(dropped, {"no time to read": 1})

    def test_no_line_is_up_for_more_than_five_seconds(self):
        """Whatever span it is handed: plan cuts spans to five seconds, and this holds it."""
        sp = self.timed([3, 12, 12])
        got, _d = describe.notes(sp, self.say(sp, "Two men talk.", "A man walks out of the room.",
                                              "A woman waits in a car."), rate=RATE)
        self.assertEqual([(n["start_frame"], n["end_frame"]) for n in got],
                         [(0, 72), (72, 192), (360, 480)])
        for n in got:
            self.assertLessEqual((n["end_frame"] - n["start_frame"]) / 24.0, describe.MAX_SECONDS)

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

    def test_another_model_starts_again(self):
        describe.save_answers(self.path, {"k": "A man walks."}, ident="other/w0/f1")
        self.assertEqual(describe.load_answers(self.path), {})
        mine = describe.identity()
        self.assertTrue(mine.endswith("/f%d" % describe.FRAMES_PER_SPAN), mine)
        describe.save_answers(self.path, {"k": "A man walks."},
                              ident=mine[:mine.rindex("/f")] + "/f99")
        self.assertEqual(describe.load_answers(self.path), {})

    def test_a_change_to_the_wording_keeps_what_the_model_said(self):
        """What the model said of some frames depends on the model, the frames and the
        question, and the frames and the question ARE an answer's key (answer_key). A
        wording change that only screens or cuts an answer differently (16: every answer of
        two films thrown away for a change to where a line is cut) asks the same question
        and has the same key; one that changes the question has another key by itself."""
        mine = describe.identity()
        older = mine.replace("/w%d/" % describe.WORDING, "/w%d/" % (describe.WORDING - 1))
        self.assertNotEqual(older, mine)
        describe.save_answers(self.path, {"k": "A man walks."}, ident=older)
        self.assertEqual(describe.load_answers(self.path), {"k": "A man walks."})
        self.assertEqual(describe.asked("A@1/w3/f4"), describe.asked("A@1/w16/f4"))
        self.assertNotEqual(describe.asked("A@1/w3/f4"), describe.asked("A@2/w3/f4"))
        self.assertNotEqual(describe.asked("A@1/w3/f4"), describe.asked("A@1/w3/f6"))
        # the edition's own identity still carries the wording: its lines are different
        self.assertIn("/w%d/" % describe.WORDING, mine)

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
        # The reason is read for 73 frames, then two spans of four seconds.
        self.tracks = [track("m1", 0, 265)]
        self.moments = [moment("m1", "Graphic Violence")]
        self.shots = [[0, 169], [169, 265]]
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
            self.gently.append(["G-rated version" in i["question"] for i in spec["items"]])
            with open(out_json, "w") as f:
                json.dump({"schema": 1, "device": "cpu", "results": [
                    {"id": i["id"], "text": (self.says_gently if "G-rated version" in i["question"]
                                             else self.says).get(i["id"], "Two men argue in a kitchen.")}
                    for i in spec["items"]]}, f)
            return True, out_json

        self.says, self.says_gently, self.gently = {}, {}, []
        describe.procs.run_capture = fake_capture
        describe.worker.run_describe = fake_describe
        # Never the machine's own card: on the Ally a test would wait for a real session.
        self.taken, self._take = [], describe.card.take
        self.addCleanup(setattr, describe.card, "take", self._take)

        def fake_take(need_mib, abort=None, **_kw):
            self.taken.append(need_mib)
            return describe.card.Hold(), ""
        describe.card.take = fake_take

    def answering(self, *turns):
        """The worker, one turn a call: how many answers it writes before it stops, and what
        it says then ("" is finished)."""
        real, left = describe.worker.run_describe, list(turns)

        def run(spec_json, out_json, **kw):
            n, why = left.pop(0)
            real(spec_json, out_json, **kw)
            with open(out_json) as f:
                doc = json.load(f)
            doc["results"] = doc["results"][:n]
            if n:
                with open(out_json, "w") as f:
                    json.dump(doc, f)
            else:
                os.unlink(out_json)
            return (True, out_json) if not why else (False, why)
        describe.worker.run_describe = run

    def ensure(self, **kw):
        args = dict(model_dir=self.model, ffmpeg="/x/ffmpeg")
        args.update(kw)
        return describe.ensure(self.tracks, self.moments, self.shots, RATE,
                               args.pop("proxy", self.proxy), self.work, **args)

    def test_each_span_is_asked_once_and_remembered(self):
        self.says = {"d0001": "Two men argue in a kitchen.", "d0002": "A man paints the house."}
        got, info = self.ensure()
        self.assertEqual([n["text"] for n in got],
                         ["Two men argue in a kitchen.", "A man paints the house."])
        self.assertEqual((info["spans"], info["asked"], info["kept"], info["why"]), (2, 2, 2, ""))
        got2, info2 = self.ensure()
        self.assertEqual(got2, got)
        self.assertEqual(info2["asked"], 0)                    # answered from describe.json
        self.assertEqual(len(self.asked), 1)

    def test_a_session_that_takes_the_card_costs_no_answer(self):
        """The pause ENDS the worker that holds the card (procs.freeze). What it had already
        said is kept, and only the rest is asked for once the session is over."""
        self.says = {"d0001": "Two men argue in a kitchen.", "d0002": "A man paints the house."}
        self.answering((1, describe.procs.GAVE_WAY), (0, describe.procs.GAVE_WAY), (9, ""))
        got, info = self.ensure()
        self.assertEqual([n["text"] for n in got],
                         ["Two men argue in a kitchen.", "A man paints the house."])
        self.assertEqual(self.asked, [["d0001", "d0002"], ["d0002"], ["d0002"]])
        self.assertEqual((info["asked"], info["why"]), (2, ""))
        self.assertEqual(len(self.taken), 3)                   # the card, asked for each time

    def test_a_worker_that_fails_halfway_is_asked_for_the_rest(self):
        """A card that fills up under it: until 2026-12-28 every answer of the film went with
        the one that failed."""
        self.says = {"d0001": "Two men argue in a kitchen.", "d0002": "A man paints the house."}
        self.answering((1, "the describing model failed on d0002: CUDA out of memory"), (9, ""))
        got, info = self.ensure()
        self.assertEqual((len(got), info["why"]), (2, ""))
        self.assertEqual(self.asked, [["d0001", "d0002"], ["d0002"]])

    def test_a_worker_that_fails_again_with_nothing_new_said_is_believed(self):
        self.answering((1, "the describing model failed on d0002: boom"),
                       (0, "the describing model failed on d0002: boom"))
        got, info = self.ensure()
        self.assertEqual(len(got), 1)                          # the one it did say is shown
        self.assertIn("boom", info["why"])

    def test_a_scene_the_model_fails_on_costs_only_itself(self):
        """Until 2026-12-29 it stood first in the next try and ended that one too: every scene behind it stayed without a line."""
        self.moments, self.tracks = [moment("m1", "Graphic Violence")], [track("m1", 0, 720)]
        asked = []
        SAID = ["", "", "A man paints a house.", "Two women carry a ladder.", "A dog barks at a car.", "A boy climbs a tree.", "A guard reads a letter.",
                "Several men push a boat.", "A cook drops a pan.", "A horse jumps over a fence."]

        def run(spec_json, out_json, **kw):
            with open(spec_json) as f:
                ids = [i["id"] for i in json.load(f)["items"]]
            asked.append(ids)
            said = ids[:ids.index("d0001")] if "d0001" in ids else ids
            with open(out_json, "w") as f:
                json.dump({"schema": 1, "results": [{"id": i, "text": SAID[int(i[-1])]} for i in said]}, f)
            return (False, "the describing model failed on d0001: boom") if "d0001" in ids else (True, out_json)
        describe.worker.run_describe = run
        got, info = self.ensure()
        self.assertEqual(asked[0][0], "d0001")
        self.assertEqual(asked[1:], [asked[0][1:] + ["d0001"]])
        self.assertEqual(len(got), len(asked[0]) - 1)
        self.assertIn("boom", info["why"])                     # and the report says so
        self.assertNotIn("left_out", info)

    def test_a_thing_is_not_hurt(self):
        """2026-12-29: at G "The power is cut." read "The power is hurt."."""
        for before in ("The power", "A cake", "A tree", "A man's sword", "A car with a person inside", "A box in the house", "Two men stand as the rope"):
            self.assertTrue(describe.a_thing(before, "is cut"), before)
        for before in ("A man", "A guard", "A man in a car", "A dog", "A man's arm", "A man falls and", "Another man who", "As a car burns, a woman",
                       "A group of men", "His hand", "Jules", "Several men", "A guard and a driver", "The driver", "Two men stand as he"):
            self.assertFalse(describe.a_thing(before, "is cut"), before)
        self.assertFalse(describe.a_thing("The ogress", "is stabbed"))
        for said, g in (("The power is cut in the building.", "The power is cut in the building."), ("A door is kicked in by two men.",) * 2,
                        ("A man's sword is bloody.", "A man's sword is stained."), ("A guard is cut by a man.", "A guard is hurt by a man."),
                        ("A man shoots pool in a bar.", "A man plays pool in a bar."), ("A woman shoots a basketball.", "A woman throws a basketball."),
                        ("A guard kills the lights.", "A guard turns off the lights.")):
            self.assertEqual(describe.clean(said, ["graphic violence"], tier="G")[0], g)

    def test_only_an_answer_that_has_none_says_nothing(self):
        for said in ("A man is unable to breathe.", "A man says that he feels nothing.", "A man filters coffee in a kitchen."):
            self.assertEqual(describe.clean(said, ["graphic violence"], tier="PG")[0], said)
        for said in ("It is unclear what happens.", "The scene cannot be described.", "Nothing happens in the room.", "I can't tell what this is.",
                     "Unable to see what is going on.", "There is nothing to see here."):
            self.assertEqual(describe.clean(said, ["graphic violence"], tier="PG"), (None, "says nothing"), said)
        for said in ("The scene is filtered for violence.", "The filter hides a man."):
            self.assertEqual(describe.clean(said, ["graphic violence"], tier="PG"), (None, "repeats the question"), said)

    def test_a_cancelled_film_keeps_what_was_said(self):
        """User, of Deactivate: "it should continue where it left off when re-activated, not
        at the beginning of the step"."""
        self.says = {"d0001": "Two men argue in a kitchen.", "d0002": "A man paints the house."}
        self.answering((1, describe.cancel.REASON), (9, ""))
        self.ensure()
        got, info = self.ensure()
        self.assertEqual((len(got), info["asked"]), (2, 1))
        self.assertEqual(self.asked, [["d0001", "d0002"], ["d0002"]])

    def test_an_old_runs_answers_are_never_read_as_this_ones(self):
        """The spans are numbered again every time, so "d0001" in a file left by the run
        before can be another scene."""
        os.makedirs(self.work)
        with open(os.path.join(self.work, "said.json"), "w") as f:
            json.dump({"schema": 1, "results": [{"id": "d0001", "text": "A dog barks at a car."}]}, f)
        describe.worker.run_describe = lambda *a, **k: (False, "could not start the describing worker")
        got, _info = self.ensure()
        self.assertEqual(got, [])

    def test_a_card_that_never_comes_free_is_a_reason_not_a_failure(self):
        describe.card.take = lambda *a, **k: (None, "another program is using the graphics card")
        got, info = self.ensure()
        self.assertEqual((got, info["why"]), ([], "another program is using the graphics card"))
        self.assertEqual(self.asked, [])

    def test_the_model_needs_its_own_size_and_a_little_more(self):
        self.assertEqual(describe.card_need({"files": [{"bytes": 8 * 1024 ** 3}, {"bytes": 0}]}),
                         8 * 1024 + describe.CARD_ROOM_MIB)
        self.assertEqual(describe.card_need(None), describe.CARD_ROOM_MIB)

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
                     "d0002": "A man paints the house."}
        got, info = self.ensure()
        self.assertEqual([(n["start_frame"], n["text"]) for n in got],
                         [(169, "A man paints the house.")])
        self.assertEqual(info["dropped"], {"dwells on an injury": 1})

    def test_the_films_own_filtered_words_are_screened(self):
        self.says = {"d0001": "A sign reads damn the torpedoes.", "d0002": "A man paints the house."}
        got, info = self.ensure(banned=lambda w: w == "damn")
        self.assertEqual(len(got), 1)
        self.assertEqual(info["dropped"], {"prints a filtered word": 1})

    def test_a_g_edition_asks_the_plain_question_and_softens_the_answer(self):
        self.moments = [moment("m1", "Sex", "nudity")]
        self.says = {"d0001": "Two characters have sex in a kitchen.",
                     "d0002": "A man paints the house."}
        got, info = self.ensure(tier="G")
        self.assertEqual([n["text"] for n in got],
                         ["Two people kiss in a kitchen.", "A man paints the house."])
        self.assertEqual((info["asked"], info["asked_gently"]), (2, 0))
        self.assertEqual(self.gently, [[False, False]])        # one ask, the plain question
        got_pg, info_pg = self.ensure(tier="PG")
        # PG is worded from the same answers. Only the stretch's first span is asked again:
        # the reason above it reads "A kissing scene" at G and "A sex scene" at PG, so the
        # line under it has a different number of words to be read in (words_for's lead).
        self.assertEqual(self.asked[-1], ["d0001"])
        self.assertEqual(got_pg[0]["text"], "Two people have sex in a kitchen.")

    def test_the_gentle_question_is_asked_only_of_what_g_cannot_show(self):
        """MEASURED 2026-12-28 on Drive at G, 1:05:11: a hammer attack in a dressing room is
        filed under Nudity, so it was asked the gentle question ("say it in words fit for a
        young child") and the model answered "A man helps another person who is lying on
        the floor." The plain question's answer, "A man attacks another with a hammer in a
        room.", is one the code tones down itself. So the plain question is asked of every
        span first, and the gentle one only of a span whose plain answer G cannot show."""
        self.moments = [moment("m1", "Nudity & Immodesty", "nudity")]
        self.says = {"d0001": "A man attacks another with a hammer in a room.",
                     "d0002": "A man injects a drug into his arm with a syringe."}
        self.says_gently = {"d0001": "A man helps another person who is lying on the floor.",
                            "d0002": "A man sits down and feels sleepy."}
        got, info = self.ensure(tier="G")
        self.assertEqual([n["text"] for n in got],
                         ["A man hurts another in a room.", "A man sits down and feels sleepy."])
        self.assertEqual(self.asked, [["d0001", "d0002"], ["d0002"]])
        self.assertEqual(self.gently, [[False, False], [True]])
        self.assertEqual((info["asked"], info["asked_gently"]), (2, 1))
        got2, info2 = self.ensure(tier="G")                     # both answers are remembered
        self.assertEqual(got2, got)
        self.assertEqual((info2["asked"], info2["asked_gently"]), (0, 0))
        self.assertEqual(len(self.asked), 2)

    def test_a_violent_scene_is_never_asked_gently(self):
        """The gentle question is what made a rescue of an attack (describe._violence_question).
        A violent span whose plain answer G cannot show shows nothing."""
        self.says = {"d0001": "A man is shot in a car.", "d0002": "A man paints the house."}
        self.says_gently = {"d0001": "A man rests in a car."}
        got, info = self.ensure(tier="G")
        self.assertEqual([n["text"] for n in got], ["A man is hurt in a car.", "A man paints the house."])
        self.says = {"d0001": "A man stabbing motion repeats again.", "d0002": "A man paints the house."}
        shutil.rmtree(self.work)
        got, info = self.ensure(tier="G")
        self.assertEqual([n["text"] for n in got], ["A man paints the house."])
        self.assertEqual(info["asked_gently"], 0)
        self.assertTrue(all(not any(g) for g in self.gently))

    def test_a_gentle_answer_that_fails_leaves_the_plain_ones(self):
        self.moments = [moment("m1", "Sex", "nudity")]
        self.says = {"d0001": "Two people lie naked in a bed.", "d0002": "A man paints the house."}
        calls = []
        real = describe.worker.run_describe

        def flaky(spec_json, out_json, **kw):
            calls.append(1)
            if len(calls) in (2, 3):
                return False, "the describing worker did not finish in 5s"
            return real(spec_json, out_json, **kw)
        describe.worker.run_describe = flaky
        got, info = self.ensure(tier="G")
        self.assertEqual([n["text"] for n in got], ["A man paints the house."])
        self.assertIn("did not finish", info["why"])

    def test_a_violent_scene_is_asked_once_for_g_and_pg(self):
        """2026-12-28: a G edition asks of a violent span what a PG edition asks
        (describe._violence_question), so the second of the two for one film is worded
        from the answers the first was given, and only the wording differs."""
        self.says = {"d0001": "A man attacks another with a hammer in a room.",
                     "d0002": "A man paints the house."}
        got_pg, info_pg = self.ensure(tier="PG")
        self.assertEqual(info_pg["asked"], 2)
        self.assertEqual(got_pg[0]["text"], "A man attacks another with a hammer in a room.")
        with open(os.path.join(self.work, "spec.json")) as f:
            self.assertNotIn("G-rated", json.load(f)["items"][0]["question"])
        got, info = self.ensure(tier="G")
        self.assertEqual(info["asked"], 0)                     # nothing is asked again
        self.assertEqual([n["text"] for n in got],
                         ["A man hurts another in a room.", "A man paints the house."])
        self.assertEqual(len(self.asked), 1)
        got13, info13 = self.ensure(tier="PG-13")
        self.assertEqual(info13["asked"], 2)                   # PG-13 asks exactly how

    def test_a_stopped_film_describes_nothing(self):
        stop = threading.Event()
        stop.set()
        got, info = self.ensure(abort=stop)
        self.assertEqual(got, [])
        self.assertEqual(self.asked, [])

    def test_reading_the_frames_says_how_far_it_is(self):
        # Live-caught 2026-12-28 on the Ally, Pulp Fiction: 2,007 s of black is some 1,900
        # frames to pull before the model is asked anything, and the page read "describing
        # what is behind the black screens | 0/None" for a quarter of an hour.
        said = []
        got, info = self.ensure(on_frames=lambda n, total: said.append((n, total)))
        self.assertEqual(info["asked"], 2)
        frames = len([n for n in os.listdir(self.work) if n.startswith("f") and n.endswith(".jpg")])
        self.assertGreaterEqual(frames, 4)
        self.assertEqual(sorted(said), [(n, frames) for n in range(1, frames + 1)])

    def test_the_frames_are_read_side_by_side(self):
        # MEASURED the same day: one ffmpeg a frame, one after another, read 2 frames a second
        # on a machine with fourteen idle threads.
        met = threading.Barrier(2)
        pairs, alone = [], []

        class _R(object):
            aborted, returncode, stderr = False, 0, ""

        def capture(cmd, abort=None, **_kw):
            try:
                met.wait(timeout=2)
                pairs.append(1)
            except threading.BrokenBarrierError:
                alone.append(1)
            with open(cmd[-1], "wb") as f:
                f.write(b"jpg")
            return _R()
        describe.procs.run_capture = capture
        got, info = self.ensure()
        self.assertGreaterEqual(len(pairs), 2)
        self.assertEqual(info["asked"], 2)
        self.assertGreaterEqual(describe.FRAME_READERS, 2)

    def test_a_frame_cut_off_mid_write_is_not_kept(self):
        # ffmpeg writes straight into the file it is given. One killed or failed part-way left
        # a broken picture under the frame's name, which the next run took as read.
        class _R(object):
            aborted, returncode, stderr = False, 1, "killed"

        def capture(cmd, abort=None, **_kw):
            with open(cmd[-1], "wb") as f:
                f.write(b"half a jp")
            return _R()
        describe.procs.run_capture = capture
        got, info = self.ensure()
        self.assertEqual((got, info["asked"], self.asked), ([], 0, []))
        self.assertEqual([n for n in os.listdir(self.work) if n.endswith(".jpg")], [])

    def test_a_stop_while_the_frames_are_read_describes_nothing(self):
        stop = threading.Event()

        class _R(object):
            aborted, returncode, stderr = True, -15, ""

        def capture(cmd, abort=None, **_kw):
            stop.set()
            return _R()
        describe.procs.run_capture = capture
        got, info = self.ensure(abort=stop)
        self.assertEqual((got, self.asked), ([], []))
        self.assertEqual(info["why"], describe.cancel.REASON)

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



class ViolenceTests(unittest.TestCase):
    """User-dictated 2026-12-27: "any time there is violence the description should explain
    what it is, and then that can be toned down the lower the rating is selected"; and "there
    can be sequentially more than one description"."""

    V = ["graphic violence"]

    def test_which_reasons_are_violent(self):
        for r in ("graphic violence", "violence", "gore"):
            self.assertTrue(describe.violent([r]))
        self.assertTrue(describe.violent(["nudity", "violence"]))
        for r in ("nudity", "a sex scene", "kissing", "a medical or bodily scene"):
            self.assertFalse(describe.violent([r]))
        self.assertFalse(describe.violent(None))

    def test_the_tiers_are_three_grades(self):
        self.assertEqual(describe.grade("G"), describe.SOFT)
        self.assertEqual(describe.grade("PG"), describe.PLAIN)
        for t in ("PG-13", "R", None, "", "anything"):
            self.assertEqual(describe.grade(t), describe.LITERAL)
        self.assertEqual(describe.grade(" pg "), describe.PLAIN)

    def test_a_violent_span_is_asked_what_happens_and_how_someone_is_hurt(self):
        q = describe.question(self.V, 4, "PG-13", 10)
        self.assertIn("4 frames, in order, from a few seconds of one scene", q)
        self.assertIn("who does what to whom", q)
        self.assertIn("If someone is attacked, hurt or killed in them, say exactly how and with what", q)
        self.assertIn("at most 10 words", q)
        self.assertNotIn("what happens in the scene", q)
        # and a span that is not violent is asked what it always was
        self.assertIn("what happens in the scene", describe.question(["nudity"], 4, "PG-13", 10))

    def test_the_model_is_never_handed_an_act_to_find(self):
        """MEASURED 2026-12-27 on Drive (63 violent spans, on the Ally). Asked to "name the
        act itself (shoots, stabs, beats, chokes)" and shown frames from across a whole
        scene, the model said "A man is stabbed and killed by another" of a man found beaten
        in a car park, and gave several scenes stabbings the film does not have. So the
        question names no act, says to state only what the frames show, and every line is
        asked of its own few seconds."""
        for tier in ("PG-13", "PG", "G"):
            q = describe.question(self.V, 4, tier, 10)
            for act in ("shoot", "shot", "stab", "beat", "choke", "strangle", "punch"):
                self.assertNotIn(act, q.lower(), (tier, act))
            self.assertIn("State only what these frames show", q)
            self.assertIn("never guess at what they do not show", q)
            self.assertIn("If nobody is being hurt in them, say what the people are doing", q)

    def test_the_question_is_toned_down_with_the_tier(self):
        pg13 = describe.question(self.V, 4, "PG-13", 10)
        pg = describe.question(self.V, 4, "PG", 10)
        g = describe.question(self.V, 4, "G", 10)
        self.assertNotEqual(pg13, pg)
        self.assertIn("say exactly how and with what", pg13)
        self.assertIn("but not where on the body or how badly", pg)
        self.assertIn("never mention blood", pg)
        # G is toned down by soften(), not by the question
        # (test_at_g_a_violent_span_is_asked_what_pg_is_asked)
        self.assertEqual(g, pg)
        self.assertNotIn("killed", g)

    def test_every_line_is_asked_of_its_own_few_seconds(self):
        for label, category in (("Graphic Violence", "violence"), ("Sex", "nudity")):
            got = describe.plan([track("m1", 0, 2400)], [moment("m1", label, category)], [], RATE)
            self.assertGreater(len(got), 10, label)             # 100 s: line after line
            for sp in got:
                self.assertNotIn("scene", sp)
                self.assertEqual(len(sp["frames"]), describe.FRAMES_PER_SPAN)
                self.assertTrue(sp["start_frame"] <= sp["frames"][0] < sp["frames"][-1]
                                < sp["end_frame"])

    def test_the_answer_moves_with_the_tier_and_the_words_asked(self):
        span = {"frames": [1, 2, 3, 4], "reasons": self.V, "words": 10}
        self.assertNotEqual(describe.answer_key(span, "PG"), describe.answer_key(span, "PG-13"))
        self.assertNotEqual(describe.answer_key(span, "G"), describe.answer_key(span, "PG-13"))
        self.assertNotEqual(describe.answer_key(span, "PG"),
                            describe.answer_key(dict(span, words=8), "PG"))
        body = dict(span, reasons=["a sex scene"])
        self.assertEqual(describe.answer_key(body, "PG"), describe.answer_key(body, "G"))
        self.assertNotEqual(describe.answer_key(body, "PG"),
                            describe.answer_key(body, "G", gentle=True))

    def test_a_line_that_opens_by_saying_there_is_no_violence_keeps_the_rest(self):
        """MEASURED on Drive: asked how someone is hurt, of frames where nobody is, the model
        answers the question before the scene. The viewer wants the second half."""
        for tier in ("PG-13", "PG", "G"):
            self.assertEqual(describe.clean("No violence occurs in these frames; the man stands "
                                            "calmly with arms crossed.", self.V, tier=tier),
                             ("The man stands calmly with arms crossed.", ""))
            self.assertEqual(describe.clean("No violent act occurs; two men talk in a garage.",
                                            self.V, tier=tier), ("Two men talk in a garage.", ""))
            for only in ("No violence is shown.", "There is no violence in these frames."):
                self.assertEqual(describe.clean(only, self.V, tier=tier), (None, "says nothing"))

    def test_a_line_that_only_says_nothing_happens_is_not_shown(self):
        """MEASURED 2026-12-27 on Drive's motel scene at PG-13: "No action occurs in these
        frames." was a line on the black screen. It answers the question that was asked, and
        tells the viewer nothing."""
        for tier in ("PG-13", "PG", "G"):
            for only in ("No action occurs in these frames.", "No activity is shown.",
                         "Nothing happens in these frames.", "There is no action in these frames.",
                         "Nothing violent occurs."):
                self.assertEqual(describe.clean(only, self.V, tier=tier), (None, "says nothing"),
                                 only)
            self.assertEqual(describe.clean("No action occurs in these frames; a headlight sits "
                                            "on a workbench.", self.V, tier=tier),
                             ("A headlight sits on a workbench.", ""))
            self.assertEqual(describe.clean("Nothing violent happens; two men talk in a garage.",
                                            self.V, tier=tier), ("Two men talk in a garage.", ""))

    def test_nor_one_that_only_says_nobody_does_anything(self):
        """MEASURED 2026-12-28 wording Drive's night sea (1:28:01) at PG-13 and PG: "No one
        acts; the scene is silent and still." The first half is the same non-answer in other
        words, and what is left describes a picture the viewer does not have."""
        for tier in ("PG-13", "PG", "G"):
            for only in ("No one acts; the scene is silent and still.", "No one acts.",
                         "Nobody is doing anything.", "No one is visible in these frames.",
                         "The scene is silent and still.", "The frame is dark and empty.",
                         "The image remains still."):
                self.assertEqual(describe.clean(only, self.V, tier=tier), (None, "says nothing"),
                                 only)
            self.assertEqual(describe.clean("No one acts; a car waits by the road.", self.V,
                                            tier=tier), ("A car waits by the road.", ""))
            # a scene somebody is in is a scene something is said about
            self.assertEqual(describe.clean("The scene is quiet as two men wait in a car.",
                                            self.V, tier=tier)[1], "")
            self.assertEqual(describe.clean("No one answers the phone in the kitchen.", self.V,
                                            tier=tier)[1], "")

    def test_the_viewer_of_a_black_screen_has_no_frames(self):
        """The question says "these frames", and the model says it back. Same as its camera."""
        for tier in ("PG-13", "PG", "G"):
            self.assertEqual(describe.clean("A man stands in a doorway in these frames.", self.V,
                                            tier=tier), ("A man stands in a doorway.", ""))
            self.assertEqual(describe.clean("Two men talk in a garage in this image.", self.V,
                                            tier=tier), ("Two men talk in a garage.", ""))
        self.assertEqual(describe.clean("A man hangs a picture frame on a wall.", self.V,
                                        tier="PG-13"), ("A man hangs a picture frame on a wall.", ""))

    def test_answers_screened_the_old_way_are_not_reused(self):
        self.assertGreaterEqual(describe.WORDING, 9)

    def test_a_line_cut_to_fit_keeps_the_clause_that_names_the_violence(self):
        """MEASURED 2026-12-28 on Drive's motel scene at PG: "A man enters a room, then attacks
        another man with a tool." had 3.0 s, was cut at its comma, and the black screen read
        "A man enters a room." (user-dictated 2026-12-27: "any time there is violence the
        description should explain what it is"). The half that is kept is the half that
        says it."""
        self.assertEqual(describe.fitted("A man enters a room, then attacks another man with a "
                                         "tool.", 37), "A man attacks another man.")
        self.assertEqual(describe.fitted("A man enters a room, then kills another man.", 37),
                         "A man kills another man.")
        self.assertEqual(describe.fitted("A masked man walks into a shop and then shoots the "
                                         "clerk behind the counter.", 40),
                         "A masked man shoots the clerk.")
        self.assertEqual(describe.fitted("A woman opens a door and hits a man with a bottle.", 30),
                         "A woman hits a man.")

    def test_the_clause_that_names_it_may_have_its_own_subject(self):
        self.assertEqual(describe.fitted("Two men argue in a kitchen, then one shoots the other "
                                         "in the chest.", 30), "One shoots the other.")

    def test_at_g_the_softened_act_is_still_the_half_that_is_kept(self):
        self.assertEqual(describe.fitted("A man enters a room, then hurts another man.", 37),
                         "A man hurts another man.")

    def test_a_subject_that_cannot_be_told_is_not_guessed(self):
        """No person noun in the first clause's opening words: the line is cut as it always
        was, and says less, never something untrue."""
        self.assertEqual(describe.fitted("The door of the room opens slowly, then shoots are "
                                         "heard outside.", 36), "The door of the room opens slowly.")
        self.assertEqual(describe.act_clause("Lights flicker in a hallway, then stabs of pain."),
                         None)

    def test_a_line_that_names_the_violence_first_is_cut_as_before(self):
        self.assertEqual(describe.fitted("A man is attacked in a lift, and the driver runs.", 30),
                         "A man is attacked in a lift.")
        self.assertEqual(describe.act_clause("A man is attacked in a lift, and the driver runs."),
                         None)
        self.assertEqual(describe.act_clause("Two men talk in a garage, then one leaves."), None)

    def test_one_man_attacks_another_is_a_whole_sentence(self):
        """MEASURED the same day, PG-13: "One man attacks another with a metal rod." was 0.1 s
        too long for its 3.1 s, was cut to "One man attacks" (a line may not end on
        "another"), and the scene's opening blow was not shown at all. After a verb that
        takes it, "another" is who it was done to."""
        self.assertEqual(describe.fitted("One man attacks another with a metal rod.", 39),
                         "One man attacks another.")
        self.assertEqual(describe.fitted("Two men argue, and then one shoots the other in "
                                         "the chest.", 30), "One shoots the other.")
        # Anywhere else it is still a word a line cannot end on, and the word that held it
        # goes too ("A man hands" is no sentence either).
        self.assertEqual(describe.shorten("A man hands another man a gun", 21), "A man")

    def test_a_reworded_line_keeps_its_grammar(self):
        """MEASURED on Drive: "A man with a injured face"."""
        raw = "A man with a bloody face looks into a room."
        self.assertEqual(describe.clean(raw, self.V, tier="PG-13"), (raw, ""))
        self.assertEqual(describe.clean(raw, self.V, tier="PG"),
                         ("A man with an injured face looks into a room.", ""))
        self.assertEqual(describe.clean(raw, self.V, tier="G"),
                         ("A man with a hurt face looks into a room.", ""))

    def test_the_line_says_where_a_man_looks_not_where_the_camera_is(self):
        self.assertEqual(describe.clean("A man stands with arms crossed, looking off-camera.",
                                        self.V, tier="PG-13"),
                         ("A man stands with arms crossed, looking away.", ""))
        self.assertEqual(describe.clean("A man with an injured face looks toward the camera.",
                                        self.V, tier="PG"),
                         ("A man with an injured face looks ahead.", ""))
        self.assertEqual(describe.clean("A man holds a camera in a car.", self.V, tier="PG"),
                         ("A man holds a camera in a car.", ""))
        # "The viewer" is the camera by another name. MEASURED 2026-12-28 on Drive (1:01:59,
        # 1:02:03, 1:02:16): "A man stands in a doorway, looking toward the viewer." was
        # thrown out three times as the question handed back.
        self.assertEqual(describe.clean("A man stands in a doorway, looking toward the viewer.",
                                        self.V, tier="PG"),
                         ("A man stands in a doorway, looking ahead.", ""))
        # the question handed back is still not shown
        self.assertEqual(describe.clean("The viewer has chosen not to see this scene.", self.V,
                                        tier="PG"), (None, "repeats the question"))
        # Somebody who is out of the picture is not "away": MEASURED 2026-12-28 reading
        # Drive's lines, "A man points a gun at someone away."
        self.assertEqual(describe.clean("A man points a gun at someone off-screen.", self.V,
                                        tier="PG-13"), ("A man points a gun at someone.", ""))
        self.assertEqual(describe.clean("A woman sits on a bed, speaking to someone "
                                        "off-screen.", self.V, tier="PG"),
                         ("A woman sits on a bed, speaking to someone.", ""))
        self.assertEqual(describe.clean("A man glances off camera, then sits.", self.V,
                                        tier="PG"), ("A man glances away, then sits.", ""))
        self.assertEqual(describe.clean("Off-screen, a man shouts at a woman.", self.V,
                                        tier="PG"), ("A man shouts at a woman.", ""))

    def test_a_cut_never_ends_inside_a_phrase(self):
        """MEASURED on Drive: "...in a parking garage" cut to fit read "...in a parking."."""
        whole = "A man leans against a wall in a parking garage."
        self.assertEqual(describe.fitted(whole, 41), "A man leans against a wall.")
        self.assertEqual(describe.fitted(whole, len(whole)), whole)
        self.assertEqual(describe.fitted("Two men talk in a garage beside a red car.", 30),
                         "Two men talk in a garage.")
        # the word before "of" goes with it, and the phrase it was in
        self.assertEqual(describe.fitted("A man with a hammer threatens another man in a room "
                                         "full of mirrors.", 60),
                         "A man with a hammer threatens another man.")
        self.assertEqual(describe.fitted("A man waits by a car in front of a motel at night.", 38),
                         "A man waits by a car.")

    def test_a_cut_inside_a_clause_takes_the_whole_clause(self):
        """MEASURED 2026-12-28 on Pulp Fiction's first edition, read line by line: six of its
        366 lines stopped on the subject of a clause whose verb was cut away."""
        for whole, limit, shown in (
                ("Two men are restrained and gagged while a police officer approaches.", 60,
                 "Two men are restrained and gagged."),
                ("Two men stand near a window while a third man speaks to them.", 50,
                 "Two men stand near a window."),
                ("A man in the driver's seat speaks while another man in the backseat reacts.",
                 55, "A man in the driver's seat speaks."),
                ("Two men are restrained; a guard points.", 34, "Two men are restrained."),
                ("A man is gagged; a security guard points.", 36, "A man is gagged."),
                # a clause that got as far as what its subject does is kept
                ("A man holds a gun while another watches from the doorway.", 45,
                 "A man holds a gun while another watches."),
                ("A man holds a gun while others react in a room.", 40,
                 "A man holds a gun while others react."),
                ("A man holds a mug while standing in a kitchen.", 40,
                 "A man holds a mug while standing."),
                ("A man looks out a window, then turns to face the wall.", 52,
                 "A man looks out a window, then turns."),
                # a comma in the second half is still the first place to stop
                ("A man looks out a window, then turns to face the wall.", 45,
                 "A man looks out a window."),
                ("A woman sits, then a man removes his shirt.", 37, None),
                ("Officer watches as two men are restrained in a room.", 44,
                 "Officer watches as two men are restrained."),
                # and one cut at a comma inside it
                ("Two men stand in a kitchen while one, holding a mug, speaks to the other.",
                 60, "Two men stand in a kitchen.")):
            self.assertEqual(describe.fitted(whole, limit), shown, whole)
            self.assertEqual(describe.fitted(whole, len(whole)), whole)

    def test_a_whole_line_never_ends_on_a_clause_with_no_doing_word(self):
        """MEASURED 2026-12-28 wording Pulp Fiction's revival scene at PG-13: "Man looks
        shocked as woman with blood on her." came from the model whole, full stop and all, so
        nothing was cut and nothing looked at its last clause. A last clause that only names
        somebody and where they are goes. Of the 462 lines two editions show it is the only
        one; "while women wait" and "while a gun and knife lie on a table" are left alone
        (the cut's own test would have taken both)."""
        V = ["graphic violence"]
        for raw, shown in (
                ("Man looks shocked as woman with blood on her.", "Man looks shocked."),
                ("A man stands while another man in a suit.", "A man stands."),
                ("A woman waits as a man with a gun.", "A woman waits."),
                # these say what their subject does
                ("A man talks on phone while women wait.", None),
                ("A sheriff holds a knife while a gun and knife lie on a table.", None),
                ("A man waits as a man with a gun watches.", None),
                ("A man holds a gun while another watches from the doorway.", None),
                ("A man looks out a window, then turns to face the wall.", None),
                ("Two men are restrained; a guard points.", None),
                # and a line that is one clause is never touched
                ("A woman with a towel on her head.", None)):
            self.assertEqual(describe.clean(raw, V, tier="PG-13"), (shown or raw, ""), raw)

    def test_a_clause_has_said_something_once_its_subject_does_something(self):
        for words, opener, said in (
                (["a", "police", "officer"], "while", False),
                (["another", "man"], "while", False),
                (["a", "third", "man"], "while", False),
                (["two", "men", "in", "suits"], "while", False),
                (["a", "man"], "then", False),
                (["his", "glasses"], "while", False),
                (["another", "man", "sits"], "while", True),
                (["one", "sips"], "", True),
                (["standing"], "while", True),
                (["others", "react"], "while", True),
                (["two", "people", "embrace"], "as", True),
                (["two", "men", "are", "restrained"], "as", True),
                (["turns"], "then", True),
                (["is", "lying"], "who", True),
                ([], "while", False)):
            self.assertIs(describe._says_something(words, opener), said, (words, opener))

    def test_a_cut_that_takes_a_things_name_takes_the_word_that_held_it(self):
        """The same day: "A man in the driver's seat holds." A line that ends on "a" or "the"
        has lost the thing named, and the word before it was about that thing."""
        # (it read "A man in the driver's seat." until the cut learned that who somebody is
        # and where is no sentence: CutEndTests)
        self.assertIsNone(describe.fitted("A man in the driver's seat holds an injured hand.", 43))
        self.assertEqual(describe.fitted("A woman watches a man open the door of a car.", 34),
                         "A woman watches a man.")
        self.assertEqual(describe.shorten("A man walks past another man in a hallway", 26),
                         "A man walks")
        # a thing named in full is kept
        self.assertEqual(describe.fitted("A man holds a gun in a parking garage.", 30),
                         "A man holds a gun.")

    def test_blood_on_a_thing_is_not_an_injury(self):
        """MEASURED the same day at PG: "Two men show injured soaps to a third", "holds an
        injured object", "an injured stick". A person or a part of one is injured; a thing
        just loses the word."""
        for raw, pg in (
                ("Two men show bloody soaps to a third.", "Two men show soaps to a third."),
                ("One man holds a bloody object while another leans forward.",
                 "One man holds an object while another leans forward."),
                ("A man wields a weapon while another man holds a bloody stick.",
                 "A man wields a weapon while another man holds a stick."),
                ("A man holds a blood-stained cloth.", "A man holds a cloth."),
                ("A man picks up an bloodied umbrella.", "A man picks up an umbrella."),
                ("One man shows a bloody hand to another man in a car.",
                 "One man shows an injured hand to another man in a car."),
                ("A bloody man sits in a car.", "An injured man sits in a car."),
                ("A man with a bloody nose wipes his face.",
                 "A man with an injured nose wipes his face.")):
            self.assertEqual(describe.clean(raw, self.V, tier="PG"), (pg, ""), raw)
            self.assertEqual(describe.clean(raw, self.V, tier="PG-13"), (raw, ""), raw)

    def test_the_same_line_down_the_ladder(self):
        ladder = (
            ("A man is shot in the head and killed.",
             "A man is shot in the head and killed.", "A man is shot and killed.",
             "A man is hurt."),
            ("A man stomps another man's head in an elevator.",
             "A man stomps another man's head in an elevator.",
             "A man stomps another man in an elevator.",
             "A man hurts another man in an elevator."),
            ("A man is beaten to death with a bat.",
             "A man is beaten to death with a bat.", "A man is beaten with a bat.",
             "A man is hurt."),
            ("A man stabs another man in the neck with a knife and he dies.",
             "A man stabs another man in the neck with a knife and he dies.",
             "A man stabs another man with a knife and he dies.",
             "A man hurts another man."),
            ("A man, bloodied and bruised, stands in a bathroom after a fight.",
             "A man, bloodied and bruised, stands in a bathroom after a fight.",
             "A man, bruised, stands in a bathroom after a fight.",
             "A man, bruised, stands in a bathroom after a fight."),
            ("A man holds a woman's mouth, then points a gun at her.",
             "A man holds a woman's mouth, then points a gun at her.",
             "A man holds a woman's mouth, then points a gun at her.",
             "A man holds a woman's mouth, then threatens her."),
            # MEASURED 2026-12-28 on Drive's answers: 1:05:37 read "A man threatens another
            # man's head." at G, and 1:05:47 went onto a G black screen as the model wrote it.
            ("A man holds a hammer to another man's head.",
             "A man holds a hammer to another man's head.",
             "A man holds a hammer to another man's head.",
             "A man threatens another man."),
            ("One person forces a hammer into another person's mouth.",
             "One person forces a hammer into another person's mouth.",
             "One person forces a hammer into another person's mouth.",
             "One person threatens another person."),
            ("A man presses a gun against a woman's back.",
             "A man presses a gun against a woman's back.",
             "A man presses a gun against a woman's back.",
             "A man threatens a woman."),
        )
        for raw, pg13, pg, g in ladder:
            self.assertEqual(describe.clean(raw, self.V, tier="PG-13"), (pg13, ""), raw)
            self.assertEqual(describe.clean(raw, self.V, tier="PG"), (pg, ""), raw)
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (g, ""), raw)

    def test_a_weapon_put_somewhere_that_is_nobody_is_no_threat(self):
        for line in ("A man puts a hammer in a toolbox.",
                     "A man presses a blade against a strap.",
                     "A woman holds a bat over a table."):
            self.assertEqual(describe.soften(line), line)
        # and somebody threatened keeps what is theirs unless it is a part of them
        self.assertEqual(describe.soften("A man points a gun at a woman's young son."),
                         "A man threatens a woman's young son.")

    def test_toning_down_leaves_a_line_that_is_not_violent_alone(self):
        """MEASURED on Drive: under GRAPHIC VIOLENCE the model said a man "carefully cuts a
        piece of meat" and "a mechanic works on a car engine". Neither is a man hurt."""
        for raw in ("A man sits in the back of a car.", "Two men are fighting in a kitchen.",
                    "A man waits by a door.", "A man puts his hand on the back of a chair.",
                    "A man with glasses carefully cuts a piece of meat.",
                    "A mechanic works on a car engine in a cluttered garage.",
                    "A man kicks a door open and walks in.", "A man hits the brakes hard.",
                    "A man waits with his hands in his pockets.", "A woman strikes a match.",
                    "A man is holding a bottle at a bar."):
            self.assertEqual(describe.clean(raw, self.V, tier="PG"), (raw, ""), raw)
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (raw, ""), raw)

    def test_at_g_an_act_is_renamed_only_when_it_is_done_to_somebody(self):
        for raw, g in (("A man kicks another man on the floor.", "A man hurts another man on the floor."),
                       ("The driver shoots at two men in a car.", "The driver hurts two men in a car."),
                       ("A man is punching him against a wall.", "A man is hurting him against a wall."),
                       ("A driver kills a man by kicking his head in a lift.",
                        "A driver hurts a man by hurting him in a lift."),
                       ("A man with a gun walks into a motel room.", "A man walks into a motel room.")):
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (g, ""), raw)

    def test_at_g_a_violent_span_is_asked_what_pg_is_asked(self):
        """MEASURED 2026-12-28 on Drive's G edition: all 106 lines it shows, read against
        what PG had been told of the same frames. Asked for a sentence "fit for a young
        child" that says "only that someone is hurt or that people fight", the model made
        the scene kind instead of quiet: 1:05:11 "A man helps another person who is lying on
        the floor." (PG: "A man attacks another with a hammer in a room."), 0:59:07 "A man
        points his finger at someone." (a handgun), 1:01:49 "Two people are in a room." (one
        attacks the other with a rod), 1:33:41 "Someone is holding a small animal in a car."
        (a hand gripping clothing). The user's rule lets a G line say less, "if the plot is
        still maintained"; a rescue where there was an attack is another plot. So the model
        is asked the plain question and the CODE says it softly, where every rewrite can be
        read and tested."""
        for words in (6, 10, 16):
            self.assertEqual(describe.question(self.V, 4, "G", words),
                             describe.question(self.V, 4, "PG", words))
        g = describe.question(self.V, 4, "G", 10)
        self.assertNotIn("young child", g)
        self.assertNotIn("G-rated", g)
        self.assertIn("who does what to whom", g)
        # so a G edition made after a PG one of the same film asks the model nothing again
        span = {"frames": [1, 2, 3, 4], "reasons": self.V, "words": 10}
        self.assertEqual(describe.answer_key(span, "G"), describe.answer_key(span, "PG"))
        # a scene that is not violent still has the question his rule was dictated for, as
        # its SECOND question (EnsureTests: asked only of what G cannot show)
        self.assertIn("say only that they kiss or are together",
                      describe.question(["a sex scene"], 4, "G", 10, gentle=True))
        # and a violent one has no gentle question at all
        self.assertEqual(describe.question(self.V, 4, "G", 10, gentle=True), g)

    def test_an_act_going_on_is_a_whole_word(self):
        """"is cutting" read "is hurtting" on a G black screen: "cut" was found inside it."""
        self.assertEqual(describe.soften("A man is cutting a tattoo off of his shoulder."),
                         "A man is cutting a tattoo off of his shoulder.")
        self.assertEqual(describe.soften("A man is hitting another man."), "A man is hurting another man.")

    def test_what_pg_is_told_as_g_says_it(self):
        """Every line here is the model's own, of Drive or Pulp Fiction, to the plain
        question (649 distinct answers, all run through the G screen 2026-12-28). Not the
        act, the weapon or the death; who is hurt and by whom stays."""
        for raw, g in (
                ("One man attacks another with a rod.", "One man hurts another."),
                ("One man attacks another with a metal rod.", "One man hurts another."),
                ("A man attacks another with a hammer in a room.", "A man hurts another in a room."),
                ("A man attacks another.", "A man hurts another."),
                ("A man attacks someone in a kitchen.", "A man hurts someone in a kitchen."),
                ("A person uses a hammer to strike another person's head.",
                 "A person hurts another person."),
                ("A man tries to stab another man.", "A man tries to hurt another man."),
                ("A man strikes a woman with a pole.", "A man hurts a woman."),
                ("A man enters a room, then attacks another man with a tool.",
                 "A man enters a room, then hurts another man."),
                ("A man beats another man with his fists while a woman watches.",
                 "A man hurts another man while a woman watches."),
                ("A man holds his side after being struck by a weapon.",
                 "A man holds his side after being hurt."),
                ("A man is restrained and tortured.", "A man is restrained and hurt."),
                ("A man is tied up and beaten.", "A man is tied up and hurt."),
                ("A man checks a room, then sees a person attacked.",
                 "A man checks a room, then sees a person hurt."),
                ("A man kicks a masked figure.", "A man hurts a masked figure."),
                ("A man presses a gun to another man's head.", "A man threatens another man."),
                ("A man shoots another man, killing him.", "A man hurts another man."),
                ("A woman is attacked by a man.", "A woman is hurt by a man."),
                ("A character is attacked and injured.", "A person is hurt."),
                ("A man holds a blade toward a sheriff.", "A man threatens a sheriff."),
                ("A man shoots a clerk in a store.", "A man hurts a clerk in a store.")):
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (g, ""), raw)

    def test_a_weapon_swung_at_a_thing_threatens_nobody(self):
        """From Pulp Fiction's answers, 2026-12-28: "A man swings a hammer at a glass
        display case." read "A man threatens a glass display case." at G."""
        for raw, g in (("A man swings a hammer at a glass display case.",
                        "A man swings a hammer at a glass display case."),
                       ("A man fires a gun at a door.", "A man fires a weapon at a door."),
                       ("A man points a gun at someone.", "A man threatens someone."),
                       ("One man points a gun at another.", "One man threatens another.")):
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (g, ""), raw)

    def test_at_g_a_firearm_that_is_only_held_is_a_weapon(self):
        """The plain question has the model name what is in a hand, and Pulp Fiction's
        answers say "holds a gun" thirteen ways. Nobody is hurt in such a line and it is
        the plot (he is armed), so it stays, toned down: a firearm is "a weapon". A tool, a
        blade or a bat that is only held keeps its name: "cuts a piece of meat with a
        weapon" would be a worse line than the knife."""
        for raw, g in (
                ("A man holds a gun, then embraces a woman.",
                 "A man holds a weapon, then embraces a woman."),
                ("Two men in suits point guns forward.", "Two men in suits point weapons forward."),
                ("A man talks on a phone while holding a rifle.",
                 "A man talks on a phone while holding a weapon."),
                ("One man hands a handgun to another.", "One man hands a weapon to another."),
                ("A man loads a machine gun in a car.", "A man loads a weapon in a car.")):
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (g, ""), raw)
            self.assertEqual(describe.clean(raw, self.V, tier="PG"), (raw, ""), raw)
        for raw in ("A man talks on a phone while holding a hammer.",
                    "A man holds a bat in a store.", "A man raises a stick above his head.",
                    "A sheriff holds a knife while another man sits.",
                    "A gunman waits by a door."):
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (raw, ""), raw)

    def test_an_act_the_g_rewrites_did_not_reach_is_not_shown(self):
        """The fence behind the rewrites, as G_WORDS has always been for a body: a word
        that can only be an attack, still in a G line after them, and the line is not
        shown (the reason above it stands alone). "Hits", "cuts", "kicks" and "strikes"
        are not such words: brakes, bread, doors and matches."""
        for raw in ("A man shoots through a door.", "Someone is stabbing at a curtain.",
                    "A man strangles in the dark.", "Two figures, one tortured, wait."):
            self.assertEqual(describe.clean(raw, self.V, tier="G"),
                             (None, "not for a G edition"), raw)
            self.assertEqual(describe.clean(raw, self.V, tier="PG")[1], "", raw)
        for raw in ("A man hits the brakes hard.", "A woman strikes a match.",
                    "A man kicks a door open and walks in."):
            self.assertEqual(describe.clean(raw, self.V, tier="G"), (raw, ""), raw)

    def test_blood_left_in_a_pg_line_is_not_shown(self):
        self.assertEqual(describe.clean("There is blood on the floor of a kitchen.", self.V,
                                        tier="PG"), (None, "not for a PG edition"))
        self.assertEqual(describe.clean("There is blood on the floor of a kitchen.", self.V,
                                        tier="PG-13")[1], "")

    def test_dwelling_on_an_injury_is_dropped_at_every_tier(self):
        for tier in ("PG-13", "PG", "G"):
            self.assertEqual(describe.clean("A man's severed hand lies on a table.", self.V,
                                            tier=tier), (None, "dwells on an injury"))

    def test_a_scene_carries_one_description_after_another(self):
        """User-dictated 2026-12-27: "there can be sequentially more than one description"."""
        sp = [{"id": "d%04d" % (k + 1), "start_frame": 96 * k, "end_frame": 96 * (k + 1),
               "frames": [96 * k + f for f in (12, 36, 60, 84)], "reasons": self.V, "lead": 0,
               "words": 8} for k in range(3)]
        answers = {describe.answer_key(sp[0], "PG"): "A man attacks another man in a lift.",
                   describe.answer_key(sp[1], "PG"): "The driver kicks the man on the floor.",
                   describe.answer_key(sp[2], "PG"): "A woman backs out of the lift."}
        got, dropped = describe.notes(sp, answers, tier="PG", rate="24/1")
        self.assertEqual([(n["start_frame"], n["end_frame"], n["text"]) for n in got],
                         [(0, 96, "A man attacks another man in a lift."),
                          (96, 192, "The driver kicks the man on the floor."),
                          (192, 288, "A woman backs out of the lift.")])
        self.assertEqual(dropped, {})



class CutEndTests(unittest.TestCase):
    """Where a line cut to fit its time may stop. Every row is one of the model's own answers
    at a length a span asked for, read off a G black screen of Pulp Fiction on 2026-12-28
    (all 334 lines of that edition) or found the same day by listing the word every cut line
    of the two films ends on (896 distinct cuts)."""

    def rows(self, rows):
        for text, limit, want in rows:
            self.assertEqual(describe.fitted(text, limit), want, (text, limit))

    def test_a_cut_never_ends_on_the_word_before_a_things_name(self):
        """ "in a dimly lit.", "holds a bloody.", "a dark parking.": the thing's name was
        the word cut away, and the phrase began further back than three words."""
        self.rows((
            ("A character sleeps peacefully in a dimly lit room.", 49,
             "A character sleeps peacefully."),
            ("A security officer sits quietly in a dimly lit room.", 51,
             "A security officer sits quietly."),
            ("A man is hurt in a dark parking garage.", 38, "A man is hurt."),
            ("Two men embrace in a dimly lit room.", 35, None),      # three words are no line
            ("A man holds a bloody object while another man looks down.", 27, None),
            ("A police officer comforts a masked person.", 41, None),
            ("A sheriff observes a masked figure and a man with a gag.", 34, None),
        ))

    def test_a_cut_never_leaves_a_verb_without_the_thing_it_held(self):
        """ "A police officer comforts.": the cut fell before "a person"."""
        self.rows((
            ("A security officer comforts a person.", 29, None),
            ("A police officer comforts a masked person.", 27, None),
            ("A man points at a waitress carrying a tray.", 37, "A man points at a waitress."),
            ("A woman is frightened by a man entering her room.", 43,
             "A woman is frightened by a man."),
        ))

    def test_somebody_and_where_they_are_is_not_a_sentence(self):
        """ "A man in the driver's seat." was up for three seconds of a man holding out a
        hurt hand: the cut took what he does and left who he is."""
        self.rows((
            ("A man in the driver's seat holds a weapon.", 41, None),
            ("A man in the driver's seat holds a bloody hand.", 46, None),
            ("A man in a mask watches another man open a window.", 35, None),
            ("A man in a tuxedo holds a mug while standing in a kitchen.", 29, None),
            ("A woman in a robe checks a pregnancy test.", 36, None),
            ("A man in the back seat is hurt.", 30, None),
        ))
        # somebody doing something is one, however short
        self.assertEqual(describe.fitted("A man in a car is hurt badly.", 26), "A man in a car is hurt.")

    def test_an_aside_between_commas_is_not_what_they_do(self):
        """ "Two men, one in a robe and one in a tuxedo." and "One man gestures while
        another, with a hurt hand.": the doing word came after the aside and was cut."""
        self.rows((
            ("Two men, one in a robe and one in a tuxedo, stand outside.", 57, None),
            ("Two men, one in a robe and one in a tuxedo, stand outside.", 49, None),
            ("Two men, both in white shirts, stand together.", 45, None),
            ("One man gestures while another, with a hurt hand, looks distressed.", 66, None),
        ))

    def test_a_comma_inside_a_things_name_is_no_place_to_stop(self):
        self.rows((
            ("A car drives through dark, snowy terrain.", 40, None),
        ))

    def test_a_phrase_after_a_comma_is_not_left_as_its_first_word(self):
        """ "A man looks up, seemingly.", "A man holds a gun, aiming."."""
        self.rows((
            ("A man looks up, seemingly calm and contemplative.", 30, "A man looks up."),
            ("A man looks upward, seemingly in thought or contemplation.", 40,
             "A man looks upward."),
            ("A man looks up, gazing toward the sky.", 37, "A man looks up."),
            ("A man sits in a bathroom, surrounded by broken glass.", 52,
             "A man sits in a bathroom."),
            ("A man speaks on a phone, his expression shifting from intense to shocked.", 48,
             "A man speaks on a phone."),
            ("A man speaks on a phone, showing increasing alarm.", 49,
             "A man speaks on a phone."),
        ))
        # a whole aside is kept: its own comma closed it
        self.assertEqual(describe.fitted("A man sits, thinking, in a car.", 30),
                         "A man sits, thinking.")

    def test_what_somebody_is_seen_doing_goes_with_the_words_it_needed(self):
        """ "another man seated.", "a syringe filled.", "a crow perched."."""
        self.rows((
            ("A man in a suit stands over another man seated in a chair.", 57,
             "A man in a suit stands over another man."),
            ("A man turns to see a crow perched above him.", 39, "A man turns to see a crow."),
            ("A man stands over a person lying down.", 37, "A man stands over a person."),
        ))
        # after "is", "while" or a word like "looks" it is what they do, and stays
        self.rows((
            ("A man holds a bat while standing in a store.", 43,
             "A man holds a bat while standing."),
            ("A man looks surprised at something in a store.", 30, "A man looks surprised."),
            ("A man and a woman are sitting on a bed together.", 36,
             "A man and a woman are sitting."),
        ))

    def test_each_other_is_who_and_the_line_may_end_on_it(self):
        self.rows((
            ("A man and a woman stand facing each other in a room.", 51,
             "A man and a woman stand facing each other."),
        ))


class CutsReadTests(unittest.TestCase):
    """MEASURED 2026-12-28: the cut rules above were run on all 1022 real answers of two
    films at every length a span can have. 322 cuts changed and every one was read; these
    are the ones that came out worse than the line they replaced."""

    def test_a_name_that_opens_the_next_clause_is_not_where_this_one_ends(self):
        line = "People are in an elevator and someone is hurt."
        self.assertEqual(describe.fitted(line, 38), "People are in an elevator.")
        self.assertEqual(describe.fitted(line, 43), "People are in an elevator.")

    def test_a_sentence_with_its_verb_is_never_only_who_and_where(self):
        self.assertEqual(describe.fitted("Someone is hurt on the floor near a bed.", 30),
                         "Someone is hurt on the floor.")
        self.assertEqual(describe.fitted("Someone is lying on the floor in a bedroom.", 32),
                         "Someone is lying on the floor.")
        self.assertEqual(
            describe.fitted("Women react with shock and distress to an unseen event.", 30),
            "Women react with shock.")
        # and the ones it is for still are
        self.assertIsNone(describe.fitted("Men in a vehicle look out, tense and alert.", 24))
        self.assertIsNone(describe.fitted(
            "Two men in a yard, one in a robe, are attacked by two shirtless men.", 26))

    def test_lying_is_not_left_without_where(self):
        # "who is lying." and "A man and woman lie." read as telling lies
        self.assertEqual(describe.fitted("A man helps another man who is lying down.", 37),
                         "A man helps another man.")
        self.assertIsNone(describe.fitted("A man and woman lie together.", 24))
        self.assertIsNone(describe.fitted("A man sits, then lies down on a bed.", 26))

    def test_what_a_thing_is_seen_doing_goes_and_the_thing_stays(self):
        self.assertEqual(
            describe.fitted("A person holds a syringe filled with a red liquid.", 26),
            "A person holds a syringe.")
        self.assertEqual(describe.fitted("A man turns to see a crow perched above him.", 30),
                         "A man turns to see a crow.")
        # never "with his arms.", never "in a dark."
        self.assertIsNone(
            describe.fitted("A man stands with his arms crossed over his chest.", 28))
        self.assertEqual(describe.fitted("A man is hurt in a dark parking garage.", 38),
                         "A man is hurt.")

    def test_getting_up_is_a_whole_thing_to_do(self):
        # "up" is a word no line ends on ("picks up | a gun"), except after what he does
        self.assertEqual(
            describe.fitted("A man gets up while a woman lies on the bed.", 34),
            "A man gets up.")
        self.assertEqual(describe.fitted("A man lies down on a bed.", 24), "A man lies down.")
        self.assertIsNone(
            describe.fitted("A woman in a red coat picks up a large hammer.", 34))
        self.assertEqual(
            describe.fitted("A red car drives down a wet, empty street at night.", 30),
            "A red car drives.")
        # and a last word in -ing is as often a thing ("setting") as something done
        self.assertIsNone(describe.fitted("Man sips drink in dim setting.", 26))

    def test_a_doing_word_that_needs_somebody_is_not_left_without_them(self):
        # "confronts | two others", "restrains | two men": no "a" or "the" to know it by
        self.assertIsNone(describe.fitted(
            "A man in a suit confronts two others in a garage.", 30))
        self.assertIsNone(describe.fitted("A police officer restrains two men in a room.", 30))
        self.assertEqual(
            describe.fitted("A man attacks another man, then a woman confronts someone.", 50),
            "A man attacks another man.")
        # what names the violence is still the line
        self.assertEqual(
            describe.fitted("A man with a hammer threatens another man in a room.", 34),
            "A man with a hammer threatens.")

    def test_a_whole_word_after_a_comma_stays(self):
        self.assertEqual(
            describe.fitted("They sit together, talking and sharing snacks.", 30),
            "They sit together, talking.")
        self.assertEqual(describe.fitted("A man looks up, seemingly calm and contemplative.", 28),
                         "A man looks up.")

    def test_a_word_for_how_somebody_looks_is_not_left_without_them(self):
        self.assertIsNone(describe.fitted("A man faces two masked men in a room.", 24))
        self.assertEqual(describe.fitted("A man faces two masked men in a room.", 30),
                         "A man faces two masked men.")


class GToneTests(unittest.TestCase):
    """What a G black screen said on Pulp Fiction (read whole, 2026-12-28) and says now."""

    def g(self, raw, reasons=("graphic violence",)):
        return describe.clean(raw, list(reasons), None, tier="G")

    def test_an_attack_is_not_named_as_where_somebody_was_hurt(self):
        self.assertEqual(self.g("A character lies injured after a violent attack."),
                         ("A person lies hurt.", ""))
        self.assertEqual(self.g("A character is injured in a violent attack."),
                         ("A person is hurt.", ""))

    def test_held_at_gunpoint_is_a_threat(self):
        self.assertEqual(self.g("A man is held at gunpoint."), ("A man is threatened.", ""))
        self.assertEqual(self.g("A man holds another man at gunpoint."),
                         ("A man threatens another man.", ""))

    def test_a_weapon_is_loaded_with_nothing_named(self):
        self.assertEqual(self.g("A man loads bullets into a machine gun."),
                         ("A man loads a weapon.", ""))

    def test_a_gag_is_called_a_gag(self):
        for tier in ("G", "PG", "PG-13"):
            self.assertEqual(
                describe.clean("Two men are restrained with red balls in their mouths.",
                               ["sexual content"], None, tier=tier),
                ("Two men are restrained and gagged.", ""), tier)
            self.assertEqual(
                describe.clean("Two men are restrained and gagged with red balls.",
                               ["sexual content"], None, tier=tier),
                ("Two men are restrained and gagged.", ""), tier)
        # a thing in a mouth that is not a gag is left alone
        tube = "A man looks surprised as a woman sits with a tube in her mouth."
        self.assertEqual(describe.clean(tube, ["graphic violence"], None, tier="PG-13"),
                         (tube, ""))

    def test_what_somebody_is_restrained_with_is_not_said(self):
        # Pulp Fiction 1:41:48 and 1:41:51, on a G black screen until 2026-12-28
        self.assertEqual(self.g("A man restrains another with a leash."),
                         ("A man restrains another.", ""))
        self.assertEqual(self.g("A masked figure holds a whip."),
                         (None, "not for a G edition"))
        # PG says both
        for raw in ("A man restrains another with a leash.", "A masked figure holds a whip."):
            self.assertEqual(describe.clean(raw, ["graphic violence"], None, tier="PG"),
                             (raw, ""))

    def test_somebody_forced_is_not_shown(self):
        text, why = self.g("A man forces a woman\u2019s mouth open.")
        self.assertIsNone(text)
        self.assertEqual(why, "not for a G edition")
        # PG says it
        self.assertEqual(describe.clean("A man forces a woman's mouth open.",
                                        ["graphic violence"], None, tier="PG")[1], "")

    def test_a_posture_is_not_described_in_a_scene_filtered_for_sex(self):
        for raw in ("A man in a mask watches another man bend over.",
                    "A masked figure stands while another man bends over a chair."):
            text, why = self.g(raw, ("sexual content",))
            self.assertIsNone(text, raw)
            self.assertEqual(why, "not for a G edition")
        # the same words where nothing of the kind is filtered are a man cleaning a car
        self.assertEqual(self.g("One man bends over as the other looks up."),
                         ("One man bends over as the other looks up.", ""))

    def test_a_child_is_never_in_a_sentence_about_a_toilet_or_a_bath(self):
        """The model called a grown man reading on a toilet "a boy" (Pulp Fiction 2:19:17).
        Whoever it is, that sentence is not one to show."""
        for tier in ("G", "PG", "PG-13"):
            for raw in ("A boy reads a book while sitting on a toilet.",
                        "A boy reads a book in a bathroom stall.",
                        "A girl stands in a shower."):
                self.assertEqual(describe.clean(raw, ["graphic violence"], None, tier=tier),
                                 (None, "names a child"), (tier, raw))
        self.assertEqual(describe.clean("A boy reads a book in a kitchen.", ["graphic violence"],
                                        None, tier="G")[1], "")


class ReadInFilmOrder(unittest.TestCase):
    """What was found reading every line of Pulp Fiction and Drive in film order at G, PG and
    PG-13, as somebody watching them would (2026-12-28)."""

    def said(self, raw, reasons=("graphic violence",), tier="PG"):
        return describe.clean(raw, list(reasons), None, tier=tier)

    def shown(self, lines, secs=5, tier="PG"):
        spans, at = [], 0
        for i in range(len(lines)):
            spans.append({"id": "d%04d" % i, "start_frame": at, "end_frame": at + secs * 24,
                          "frames": [at + 1], "reasons": ["graphic violence"], "stretch": 0})
            at += secs * 24
        answers = dict((describe.answer_key(s, tier), t) for s, t in zip(spans, lines))
        got, dropped = describe.notes(spans, answers, None, tier=tier, rate="24/1")
        return [n["text"] for n in got], dropped

    def test_a_line_names_something_its_black_screen_has_not_had(self):
        """Three minutes over talk that is heard had 36 lines of one man, one headset and one gesture (2026-12-29)."""
        lines = ("A man in a VR headset stands in an office.", "A man wears VR goggles and gestures crudely.", "A man makes a rude gesture during a long presentation.",
                 "A man uses a virtual reality device in an office.", "A woman in an office watches a man.", "Two women carry a cake.",
                 "A man in an office slowly makes an obscene gesture.", "A man falls over a chair.")
        got, dropped = self.shown(lines)
        self.assertEqual(got, [lines[0], lines[1], lines[2], lines[4], lines[5], lines[7]])
        self.assertEqual(dropped, {"names nothing new on this black screen": 2})
        # who comes to whom down the same stairs, said another way each time
        lines = ("A man descends a staircase toward a woman.", "A man approaches a woman near the stairs.", "A woman stands by the steps as a man walks down.",
                 "A woman holds a letter.")
        self.assertEqual(self.shown(lines)[0], [lines[0], lines[3]])

    def test_a_screen_that_has_said_nothing_for_a_while_says_where_things_stand(self):
        n = int(describe.NOTHING_UP_SECONDS // 5)
        got, _d = self.shown(["A man shows a woman a map in a tent."] + ["A woman in a tent looks at a map a man shows."] * (n + 2))
        self.assertEqual(len(got), 2)

    def test_another_black_screen_starts_from_nothing(self):
        spans = [{"id": "d%d" % i, "start_frame": i * 120, "end_frame": i * 120 + 120, "frames": [i * 120 + 1], "reasons": ["nudity"], "stretch": i}
                 for i in range(2)]
        lines = ("A man shows a woman a map in a tent.", "A woman in a tent looks at a map a man shows.")
        got, _d = describe.notes(spans, dict((describe.answer_key(s, "PG"), t) for s, t in zip(spans, lines)), None, tier="PG", rate="24/1")
        self.assertEqual([n["text"] for n in got], list(lines))

    def test_nobody_in_a_film_is_a_character(self):
        for raw, want in (
                ("The character stands before a closed door.",
                 "A person stands before a closed door."),
                ("A character lies still on the ground.", "A person lies still on the ground."),
                ("Two characters argue in a car.", "Two people argue in a car."),
                ("A man looks at another character.", "A man looks at another person."),
                ("A female character sits on a bed.", "A woman sits on a bed."),
                ("A man attacks the other character.", "A man attacks the other person."),
                ("A cartoon character is on a poster.", "A cartoon character is on a poster.")):
            self.assertEqual(self.said(raw), (want, ""))

    def test_a_cut_is_not_something_that_happens(self):
        self.assertEqual(self.said("A man holds a gun, then the scene cuts to a doorway."),
                         ("A man holds a gun.", ""))
        self.assertEqual(self.said("A man walks into a bar and the camera pans to a woman."),
                         ("A man walks into a bar.", ""))
        self.assertEqual(self.said("A man arrives at the scene, then moves a body."),
                         ("A man arrives at the scene, then moves a body.", ""))

    def test_two_people_doing_one_thing_are_two_people(self):
        self.assertEqual(self.said("A man talks on a phone while another man talks on a phone."),
                         ("Two men each talk on a phone.", ""))
        self.assertEqual(self.said("A woman watches TV while another watches TV."),
                         ("Two women each watch TV.", ""))
        self.assertEqual(self.said("A man holds a gun while another man holds a knife."),
                         ("A man holds a gun while another man holds a knife.", ""))

    def test_a_posture_in_an_assault_is_not_described_at_any_level(self):
        raw = "A man in a mask watches another man bend over."
        for tier in TIERS_ALL:
            self.assertEqual(self.said(raw, ("a sexual assault",), tier)[0], None, tier)
        self.assertEqual(self.said(raw, ("nudity",), "PG")[1], "")

    def test_a_blade_coming_down_is_a_threat_at_g(self):
        raw = "A man looks upward in shock as a blade descends toward him."
        self.assertEqual(self.said(raw, tier="G"),
                         ("A man looks upward in shock as he is threatened.", ""))
        self.assertEqual(self.said(raw, tier="PG"), (raw, ""))
        self.assertEqual(self.said("A knife falls on the floor of a room.", tier="G"),
                         ("A knife falls on the floor of a room.", ""))

    KITCHEN = ("Two men sip from mugs in a kitchen.", "Two men stand in a kitchen.",
               "Two men stand in a kitchen holding mugs.", "A man holds a mug while speaking.",
               "One man sips from a mug while another stands nearby.")

    def test_people_who_stay_as_they_are_are_described_once(self):
        """Pulp Fiction, 1:58:21 to 1:59:59: twenty lines of three men with mugs in a kitchen,
        each the same picture with its words in another order, over talk that is heard."""
        got, dropped = self.shown(self.KITCHEN)
        self.assertEqual(got, [self.KITCHEN[0]])
        self.assertEqual(dropped, {"says nothing new": 4})

    def test_so_are_people_held_as_they_were(self):
        """The basement, 1:39 to 1:41: ten times that two men are restrained and gagged."""
        got, _d = self.shown(("Two men are restrained and gagged in a room.",
                              "Two men are gagged and restrained.",
                              "A man is restrained and gagged.",
                              "A man restrains two men in a room."))
        self.assertEqual(got, ["Two men are restrained and gagged in a room.",
                               "A man restrains two men in a room."])

    def test_that_they_are_held_is_news_the_first_time(self):
        lines = ("Two men sit in a dimly lit room, heads bowed.", "Two men sit bound and gagged.")
        self.assertEqual(self.shown(lines)[0], list(lines))

    def test_something_held_toward_somebody_is_a_threat_not_a_posture(self):
        lines = ("A man looks up as a blade descends toward him.", "A man is attacked by a sheriff.",
                 "A man holds a blade toward a sheriff.")
        self.assertEqual(self.shown(lines)[0], list(lines))

    def test_a_kiss_is_said_once_whoever_is_named_first(self):
        """1:18:36 to 1:19:59: a man kisses a woman, a man and woman kiss, seven times."""
        self.assertEqual(self.shown(("A woman kisses a man.", "A man kisses a woman.",
                                     "A man and woman kiss.", "A man sits on a bed."))[0],
                         ["A woman kisses a man.", "A man sits on a bed."])
        # and is news after they only stood there
        lines = ("A man and a woman stand in a room.", "A man kisses a woman.")
        self.assertEqual(self.shown(lines)[0], list(lines))

    def test_the_mood_of_a_moment_is_not_said(self):
        for raw in ("A man kisses a woman in a private moment.",
                    "A man kisses a woman in a close, intimate moment."):
            for tier in TIERS_ALL:
                self.assertEqual(self.said(raw, ("a sex scene",), tier),
                                 ("A man kisses a woman.", ""))

    def test_how_somebody_lies_in_a_sex_scene_is_said_only_at_pg13(self):
        raw = "A man kisses a woman who lies on her back."
        for tier in ("G", "PG"):
            self.assertEqual(self.said(raw, ("a sex scene",), tier), ("A man kisses a woman.", ""))
        self.assertEqual(self.said(raw, ("a sex scene",), "PG-13"), (raw, ""))
        hurt = "A man lies on his back in a street."
        self.assertEqual(self.said(hurt, tier="PG"), (hurt, ""))

    def test_anything_that_happens_is_still_said(self):
        for then in ("A man puts a mug on a table.", "A man throws a mug.",
                     "Two men clean a kitchen.", "A woman stands in a kitchen.",
                     "Three men stand in a kitchen.", "Two men stand in a kitchen, one hurt.",
                     "A man holds a gun in a kitchen."):
            self.assertEqual(self.shown((self.KITCHEN[0], then))[0], [self.KITCHEN[0], then])
        # who does what to whom, with no word in it that was not just read
        lines = ("A man shoves a woman in a kitchen.", "A woman shoves a man in a kitchen.")
        self.assertEqual(self.shown(lines)[0], list(lines))
        lines = ("A man lies on a bed.", "A man holds a gun.", "A man runs in a hallway.",
                 "Two men run.")
        self.assertEqual(self.shown(lines)[0], list(lines))

    def test_nobody_is_seen_to_come_or_go(self):
        """Stills do not show it: the model had somebody enter the shop they come out of (2026-12-29)."""
        for raw, said in (("A man exits a toy shop.", "A man is at a toy shop."), ("Two men enter a kitchen, then paint it.", "Two men are in a kitchen, then paint it."),
                          ("A woman is entering a car while a man waves.", "A woman is at a car while a man waves."),
                          ("A man leaves a room as a woman stands alone inside.", "A man is in a room as a woman stands."),
                          ("A man exits a barn through a side door, holding a bag.", "A man is at a barn, holding a bag.")):
            self.assertEqual(describe.stands(raw), said)
            self.assertEqual(self.shown((raw,))[0], [said])
        for raw in ("A woman leaves a man on the floor.", "A man leaves the car door open.", "Two men argue and one of them leaves.", "A man opens a gate to enter a room."):
            self.assertEqual(describe.stands(raw), raw)

    def test_where_it_is_stands_before_how_it_ends(self):
        for line, said in (("A man is hurt and does not get up again.", "A man is hurt in a lift and does not get up again."),
                           ("A man hurts two men, who do not get up again.", "A man hurts two men in a lift, who do not get up again."),
                           ("A man hurts a boy.", "A man hurts a boy in a lift.")):
            self.assertEqual(describe._with_place(line, " in a lift"), said)

    def test_it_is_said_again_once_it_has_been_a_while(self):
        n = int(describe.REPEAT_SECONDS // 5) + 1
        got, _d = self.shown([self.KITCHEN[0]] + [self.KITCHEN[1]] * n)
        self.assertEqual(got, [self.KITCHEN[0], self.KITCHEN[1]])


TIERS_ALL = ("G", "PG", "PG-13")


if __name__ == "__main__":
    unittest.main()
