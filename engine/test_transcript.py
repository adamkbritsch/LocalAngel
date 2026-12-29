"""The transcript at review time. Each test names the wrong mute or the wrong reading it prevents."""

import unittest

import transcript as tr


def _w(text, s, e):
    return {"text": text, "start_cs": float(s), "end_cs": float(e), "prob": 0.9}


WORDS = [_w("Nice", 0, 30), _w("pair", 35, 60), _w("of", 62, 70), _w("headlights.", 72, 140),
         _w("Thanks,", 400, 450), _w("I", 455, 460), _w("polish", 462, 520), _w("them.", 522, 580)]
SM = {"fingerprint": "fp", "source_name": "A Film.mkv", "tier": "PG",
      "media": {"rate": "24/1", "total_frames": 100000}, "shots": [[0, 50], [50, 100000]],
      "moments": []}


class LineTests(unittest.TestCase):
    def test_a_sentence_end_or_a_pause_starts_a_new_line(self):
        ls = tr.lines(WORDS)
        self.assertEqual([(l["first"], l["last"]) for l in ls], [(0, 3), (4, 7)])
        self.assertEqual(ls[0]["text"], "Nice pair of headlights.")

    def test_a_monologue_is_cut_so_it_stays_readable(self):
        many = [_w("w%d" % i, i * 10, i * 10 + 5) for i in range(100)]
        self.assertTrue(all(l["last"] - l["first"] < tr.LINE_MAX_WORDS for l in tr.lines(many)))


class PhraseTests(unittest.TestCase):
    def test_a_phrase_mutes_from_first_word_to_last_including_the_gaps(self):
        a, b = tr.phrase_frames(WORDS, 0, 3, "24/1")
        self.assertLessEqual(a, 0)
        self.assertGreaterEqual(b, int(140 / 100.0 * 24))

    def test_an_inverted_or_outside_range_is_refused(self):
        self.assertIsNone(tr.phrase_frames(WORDS, 3, 1, "24/1"))
        self.assertIsNone(tr.phrase_frames(WORDS, 0, 99, "24/1"))


class InnuendoTests(unittest.TestCase):
    def test_a_muted_phrase_is_one_language_moment_decided_mute_with_its_words_and_reason(self):
        m, why = tr.innuendo_moment(SM, WORDS, 0, 3, "sexual double meaning", "ai", confidence=0.8)
        self.assertIsNotNone(m, why)
        self.assertEqual((m["category"], m["label"], m["decision"], m["decision_source"]),
                         ("language", "innuendo", "mute", "ai"))
        self.assertEqual(m["text"], "Nice pair of headlights.")
        self.assertEqual(m["words"], [0, 3])
        self.assertEqual(m["note"], "sexual double meaning")

    def test_a_mute_without_a_reason_is_refused(self):
        self.assertIsNone(tr.innuendo_moment(SM, WORDS, 0, 3, "  ", "me")[0])

    def test_only_a_person_or_the_ai_can_make_one(self):
        self.assertIsNone(tr.innuendo_moment(SM, WORDS, 0, 3, "x", "asr")[0])


class MarkTests(unittest.TestCase):
    def test_words_under_a_language_moment_show_what_happens_to_them(self):
        a, b = tr.phrase_frames(WORDS, 4, 7, "24/1")
        sm = dict(SM, moments=[{"id": "m1", "category": "language", "label": "innuendo",
                                "start_frame": a, "end_frame": b, "decision": "mute"},
                               {"id": "m2", "category": "nudity", "label": "BUTTOCKS_EXPOSED",
                                "start_frame": 0, "end_frame": 100000, "decision": "black_box"}])
        marks = tr.word_marks(sm, WORDS, "24/1")
        self.assertEqual(sorted(marks), [4, 5, 6, 7], "a nudity moment never marks a word")
        self.assertEqual(marks[5]["decision"], "mute")

    def test_a_flagged_word_does_not_mark_its_neighbours(self):
        words = [_w("with", 1000, 1020), _w("a", 1022, 1030), _w("little", 1032, 1060),
                 _w("sex", 1062, 1100), _w("tonight", 1180, 1240)]
        a, b = tr.phrase_frames(words, 3, 3, "24/1")
        sm = dict(SM, moments=[{"id": "m1", "category": "language", "label": "sexual",
                                "start_frame": a - 12, "end_frame": b, "decision": "pending",
                                "text": "sex"}])
        self.assertEqual(sorted(tr.word_marks(sm, words, "24/1")), [3],
                         "a padded span reaching back over 'little' still marks only 'sex'")

    def test_a_word_stretched_over_a_pause_is_marked_by_the_mute_on_its_end(self):
        """The mute of a word over 2.5 s keeps its end (asr.mute_span_cs), so the mark looks there."""
        words = [_w("well", 1000, 1040), _w("Fuck!", 1040, 2540), _w("no", 2600, 2640)]
        a, b = tr.phrase_frames(words, 1, 1, "24/1")
        sm = dict(SM, moments=[{"id": "m1", "category": "language", "label": "profanity",
                                "start_frame": a, "end_frame": b, "decision": "mute", "text": "Fuck!"}])
        self.assertEqual(sorted(tr.word_marks(sm, words, "24/1")), [1])

    def test_a_hand_mute_marks_exactly_its_words(self):
        sm = dict(SM, moments=[{"id": "inn1", "category": "language", "label": "innuendo",
                                "start_frame": 0, "end_frame": 100000, "decision": "mute",
                                "words": [1, 2]}])
        self.assertEqual(sorted(tr.word_marks(sm, WORDS, "24/1")), [1, 2])

    def test_a_mute_wins_over_a_waved_through_moment_on_the_same_word(self):
        a, b = tr.phrase_frames(WORDS, 0, 0, "24/1")
        sm = dict(SM, moments=[
            {"id": "m1", "category": "language", "label": "sexual", "start_frame": a,
             "end_frame": b, "decision": "mute"},
            {"id": "m2", "category": "language", "label": "deity", "start_frame": a,
             "end_frame": b, "decision": "doesnt_count"}])
        self.assertEqual(tr.word_marks(sm, WORDS, "24/1")[0]["moment"], "m1")


class ExportTests(unittest.TestCase):
    def test_lines_carry_timecode_word_range_and_existing_marks(self):
        a, b = tr.phrase_frames(WORDS, 4, 7, "24/1")
        sm = dict(SM, moments=[{"id": "m1", "category": "language", "label": "innuendo",
                                "start_frame": a, "end_frame": b, "decision": "mute"}])
        txt, meta = tr.export_text(sm, WORDS)
        rows = txt.splitlines()
        self.assertTrue(rows[0].startswith("L0 00:00:00.000 [w0-3] Nice pair of headlights."))
        self.assertIn("{innuendo:mute}", rows[1])
        self.assertEqual(meta, {"lines": 2, "from": 0, "to": 2})

    def test_paging_falls_on_line_boundaries(self):
        txt, meta = tr.export_text(SM, WORDS, start_line=1, count=5)
        self.assertEqual(len(txt.splitlines()), 1)
        self.assertEqual((meta["from"], meta["to"]), (1, 2))


if __name__ == "__main__":
    unittest.main()
