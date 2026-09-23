"""Tests for asr.py. The DTW guard tests encode a MEASURED silent failure."""
import unittest

import asr


def tok(text, dtw, f=None, t=None, p=0.9):
    return (text, dtw, f, t, p)


class TestTranscribeCommand(unittest.TestCase):
    def test_nfa_is_always_present_with_dtw(self):
        """MEASURED 2026-09-22: with flash attention on (the DEFAULT in 1.9.4) every token comes
        back t_dtw = -1 and whisper.cpp prints NO warning. -nfa is not optional."""
        cmd = asr.build_transcribe_command("w", "m.bin", "a.wav", "out")
        self.assertIn("-nfa", cmd)
        self.assertIn("-dtw", cmd)

    def test_uses_output_json_full_not_plain(self):
        """Plain -oj omits the per-token t_dtw entirely."""
        cmd = asr.build_transcribe_command("w", "m.bin", "a.wav", "out")
        self.assertIn("-ojf", cmd)
        self.assertNotIn("-oj", cmd)

    def test_dtw_preset_matches_the_model_family(self):
        cmd = asr.build_transcribe_command("w", "m.bin", "a.wav", "out")
        self.assertEqual(cmd[cmd.index("-dtw") + 1], asr.DTW_PRESET)


class TestDtwGuard(unittest.TestCase):
    def test_rejects_an_all_minus_one_transcript(self):
        """The exact shape of the flash-attention failure, captured from a real run."""
        toks = [tok(" What", -1), tok(" the", -1), tok(" fuck", -1)]
        ok, why = asr.require_dtw(toks)
        self.assertFalse(ok)
        self.assertIn("-nfa", why)

    def test_accepts_a_good_transcript(self):
        toks = [tok(" What", 16), tok(" the", 32), tok(" fuck", 50)]
        ok, _ = asr.require_dtw(toks)
        self.assertTrue(ok)

    def test_rejects_a_mostly_untimed_transcript(self):
        """Partial timing is not usable either — the untimed words would mute nothing."""
        toks = [tok(" a", 10)] + [tok(" b", -1)] * 5
        self.assertFalse(asr.require_dtw(toks)[0])

    def test_rejects_an_empty_transcript(self):
        self.assertFalse(asr.require_dtw([])[0])


class TestTokenParsing(unittest.TestCase):
    def test_drops_special_tokens(self):
        doc = {"transcription": [{"tokens": [
            {"text": "[_BEG_]", "t_dtw": -1, "offsets": {"from": 0, "to": 0}},
            {"text": " hi", "t_dtw": 12, "offsets": {"from": 10, "to": 100}}]}]}
        self.assertEqual([t[0] for t in asr.parse_tokens(doc)], [" hi"])

    def test_empty_document_is_empty_list(self):
        self.assertEqual(asr.parse_tokens({}), [])
        self.assertEqual(asr.parse_tokens(None), [])


class TestWordAssembly(unittest.TestCase):
    def test_merges_subword_tokens_into_words(self):
        """whisper's BPE splits words; a leading space marks a word start."""
        toks = [tok(" un", 10, 0, 100), tok("belie", 20, 100, 200), tok("vable", 30, 200, 300),
                tok(" yes", 40, 300, 400)]
        words = asr.words_from_tokens(toks)
        self.assertEqual([w["text"] for w in words], ["unbelievable", "yes"])

    def test_span_is_the_union_of_offsets_and_dtw(self):
        """MEASURED: t_dtw sits ~20-30 ms AFTER offsets.to, so it marks roughly the token end and
        neither signal alone is a reliable span. The union over-covers, which is the right bias."""
        toks = [tok(" fuck", 50, 380, 480)]
        w = asr.words_from_tokens(toks)[0]
        self.assertLessEqual(w["start_cs"], 38.0)
        self.assertGreaterEqual(w["end_cs"], 50.0)

    def test_end_never_precedes_start(self):
        toks = [tok(" a", 5, 900, 950)]
        w = asr.words_from_tokens(toks)[0]
        self.assertGreaterEqual(w["end_cs"], w["start_cs"])

    def test_blank_words_are_dropped(self):
        self.assertEqual(asr.words_from_tokens([tok("  ", 10, 0, 10)]), [])


class TestMuteSpan(unittest.TestCase):
    def test_padding_is_asymmetric_and_generous(self):
        """A slightly long mute is unnoticeable; a leaked syllable is the whole failure."""
        lo, hi = asr.mute_span_cs({"start_cs": 100.0, "end_cs": 120.0})
        self.assertEqual(lo, 100.0 - asr.PAD_BEFORE_CS)
        self.assertEqual(hi, 120.0 + asr.PAD_AFTER_CS)
        self.assertGreater(asr.PAD_AFTER_CS, asr.PAD_BEFORE_CS)

    def test_never_goes_negative(self):
        lo, _ = asr.mute_span_cs({"start_cs": 2.0, "end_cs": 10.0})
        self.assertEqual(lo, 0.0)


class TestMergeSpans(unittest.TestCase):
    def test_merges_the_measured_jesus_christ_overlap(self):
        """Real padded output: 'Jesus' 0-43 and 'Christ.' 20-120 cs."""
        self.assertEqual(asr.merge_spans([(0, 43), (20, 120)]), [(0.0, 120.0)])

    def test_leaves_separated_spans_alone(self):
        self.assertEqual(asr.merge_spans([(0, 40), (130, 192)]), [(0.0, 40.0), (130.0, 192.0)])

    def test_gap_closing_joins_a_tiny_hole(self):
        """Un-muting for two centiseconds between two flagged words is a chirp, not speech."""
        self.assertEqual(asr.merge_spans([(0, 40), (42, 80)], gap_cs=5), [(0.0, 80.0)])

    def test_is_order_independent(self):
        self.assertEqual(asr.merge_spans([(130, 192), (0, 43), (20, 120)]),
                         [(0.0, 120.0), (130.0, 192.0)])

    def test_empty_is_empty(self):
        self.assertEqual(asr.merge_spans([]), [])
        self.assertEqual(asr.merge_spans(None), [])


class TestSpansToFrames(unittest.TestCase):
    def test_rounds_outward_so_a_mute_is_never_short(self):
        """floor the start, ceil the end — a mute one frame short of the syllable is a leak."""
        got = asr.spans_to_frames([(100.0, 120.0)], "24000/1001")
        a, b = got[0]
        self.assertLessEqual(a, 100.0 / 100 * 23.976)
        self.assertGreaterEqual(b, 120.0 / 100 * 23.976)

    def test_never_negative(self):
        self.assertEqual(asr.spans_to_frames([(0.0, 1.0)], "24/1")[0][0], 0)

    def test_unusable_rate_is_empty(self):
        self.assertEqual(asr.spans_to_frames([(0, 10)], "0/0"), [])


if __name__ == "__main__":
    unittest.main()
