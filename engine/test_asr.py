"""Tests for asr.py. The DTW guard tests encode a MEASURED silent failure."""
import json
import os
import shutil
import tempfile
import unittest

import asr
import card


_TAKE = card.take


def setUpModule():
    """No test here asks the machine it runs on whether a session is up: the deploy runs this
    file on the Ally, where it would wait for a real one."""
    card.take = lambda *_a, **_k: (card.Hold(), "")


def tearDownModule():
    card.take = _TAKE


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

    def test_it_is_asked_to_say_how_far_it_has_got(self):
        """Live-caught 2026-12-27 on the Ally: a quarter of an hour with nothing moving."""
        cmd = asr.build_transcribe_command("w", "m.bin", "a.wav", "out")
        self.assertIn("-pp", cmd)
        self.assertIn("-np", cmd)

    def test_a_progress_line_is_read_and_nothing_else_is(self):
        self.assertEqual(asr.progress_percent("whisper_print_progress_callback: progress =  39%"), 39)
        self.assertEqual(asr.progress_percent("whisper_print_progress_callback: progress = 100%"), 100)
        self.assertEqual(asr.progress_percent("progress = 0%"), 0)
        for line in ("ggml_metal_library_compile_all: compiled 'fa' library in 0.012 sec",
                     "output_json: saving output to 'out.json'", "progress = 250%", "", None):
            self.assertIsNone(asr.progress_percent(line), line)

    def test_a_failure_brings_back_what_whisper_said(self):
        import os
        import tempfile
        tmp = tempfile.mkdtemp()
        model = os.path.join(tmp, "m.bin")
        open(model, "w").close()
        fake = os.path.join(tmp, "whisper")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\n"
                    "echo 'load_backend: loaded' 1>&2\n"
                    "echo 'whisper_print_progress_callback: progress =  25%' 1>&2\n"
                    "echo 'whisper_print_progress_callback: progress =  80%' 1>&2\n"
                    "exit 3\n")
        os.chmod(fake, 0o755)
        import wave
        with wave.open(os.path.join(tmp, "a.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x20" * 16000)
        words, why = asr.transcribe(os.path.join(tmp, "a.wav"), os.path.join(tmp, "out"),
                                    model=model, whisper=fake)
        self.assertIsNone(words)
        self.assertIn("whisper failed", why)
        self.assertIn("progress =  80%", why)        # stderr still comes back whole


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
    def test_a_word_whisper_censored_is_read_as_the_word(self):
        """Its own stars: no rule downstream knows "f***", so it was never muted."""
        toks = [tok(" Oh,", 50, 40, 50), tok(" f", 80, 60, 70), tok("***", 90, 70, 90),
                tok(" me", 110, 90, 110), tok(".", 112, 110, 112)]
        self.assertEqual([w["text"] for w in asr.words_from_tokens(toks)], ["Oh,", "fuck", "me."])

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

    def test_end_never_precedes_start(self):
        toks = [tok(" a", 5, 900, 950)]
        w = asr.words_from_tokens(toks)[0]
        self.assertGreaterEqual(w["end_cs"], w["start_cs"])

    def test_blank_words_are_dropped(self):
        self.assertEqual(asr.words_from_tokens([tok("  ", 10, 0, 10)]), [])


class WordTimingTests(unittest.TestCase):
    """Where a word is, from whisper's own token rows (Pulp Fiction, 2026-12-28). The rule before
    this one took the widest span any signal gave, let the full stop lengthen the word, and kept
    the FIRST 2.5 s of what came out: of the 1,332 words it capped, the subtitle line's own
    estimate lay in the last 2.5 s alone 674 times and in the first 2.5 s alone 41 times. A mute
    cut from the wrong end is over before the word is said."""

    def _word(self, rows, text):
        return next(w for w in asr.words_from_tokens([tok(*r) for r in rows]) if w["text"] == text)

    def test_a_word_carries_the_mark_it_was_timed_by(self):
        """Where the sound of it ends, without the tail: a word that was only read lies between its
        neighbours' marks (subtitles.py)."""
        rows = [(" Get", 1000, 960, 1010, 0.9), (" out", 1160, 1100, 1170, 0.9), (".", 1300, 1170, 1180, 0.9)]
        self.assertEqual([w.get("mark_cs") for w in asr.words_from_tokens(rows)], [1000.0, 1160.0])

    def test_a_pause_before_a_word_is_not_part_of_it(self):
        w = self._word([(" right", 245456, 2452320, 2453220), (".", 245624, 2453220, 2453780),
                        (" God", 246376, 2461780, 2461780), ("damn", 246402, 2461780, 2461780),
                        (",", 246416, 2461780, 2461780), (" it", 246420, 2461780, 2461780)], "Goddamn,")
        lo, hi = asr.mute_span_cs(w)
        self.assertGreater(lo, 246402 - 150)
        self.assertLess(lo, 246376 - 20)
        self.assertGreaterEqual(hi, 246402)

    def test_offsets_that_lag_the_sound_do_not_move_the_word(self):
        w = self._word([(" What", 205650, 2050780, 2051900), (" the", 205652, 2051900, 2052740),
                        (" fuck", 205672, 2053340, 2053860), (" is", 205686, 2053860, 2054420)], "fuck")
        lo, hi = asr.mute_span_cs(w)
        self.assertGreater(lo, 205672 - 60)
        self.assertGreaterEqual(hi, 205672)

    def test_a_full_stop_does_not_make_the_word_longer(self):
        w = self._word([(" smiling", 128606, 1286040, 1286160), (" motherfucker", 128670, 1286450, 1288970),
                        (".", 128870, 1288970, 1289680), (" Thing", 128990, 1289680, 1290470)],
                       "motherfucker.")
        self.assertLessEqual(w["start_cs"], 128610)
        self.assertGreaterEqual(w["end_cs"], 128670)
        self.assertLessEqual(w["end_cs"], 128670 + asr.WORD_TAIL_CS)

    def test_a_word_said_before_a_pause_keeps_a_tail(self):
        """MEASURED on 50 words that stand alone: the mark sits 0.1 s before the sound's end, and
        up to 0.9 s before it on a word drawn out."""
        w = self._word([(" oh", 1000, 9900, 10000), (" shit", 1040, 10000, 10400),
                        (" anyway", 1400, 13500, 14000)], "shit")
        self.assertEqual(w["end_cs"], 1040 + asr.WORD_TAIL_CS)

    def test_but_never_into_the_word_after_it(self):
        w = self._word([(" oh", 1000, 9900, 10000), (" shit", 1040, 10000, 10400),
                        (" anyway", 1080, 10400, 10800)], "shit")
        self.assertEqual(w["end_cs"], 1080 - asr.WORD_GAP_CS)

    def test_a_word_is_never_shorter_than_it_can_be_said(self):
        """The mark of the word before can be late, which left this one 20 ms."""
        w = self._word([(" the", 1038, 10000, 10200), (" fucking", 1040, 10200, 10400),
                        (" car", 1070, 10400, 10700)], "fucking")
        self.assertLessEqual(w["start_cs"], 1040 - asr.WORD_LEAST_CS)

    def test_a_word_without_a_mark_falls_back_to_its_offsets(self):
        w = self._word([(" oh", 1000, 9900, 10000), (" shit", -1, 10100, 10400),
                        (" yes", 1100, 10700, 11000)], "shit")
        self.assertEqual((w["start_cs"], w["end_cs"]), (1010.0, 1040.0))

    STACK = [(" prepared", 423062, 4221700, 4222030), (" to", 423082, 4222030, 4222110),
             (" we", 423256, 4224310, 4224370), (" find", 423256, 4224460, 4224590),
             (" out", 423256, 4224590, 4224680), (" for", 423256, 4224680, 4224770),
             (" goddamn", 423256, 4224770, 4224990), (" sure", 423256, 4224990, 4225120),
             (" If", 423306, 4232580, 4232740)]

    def test_words_stacked_on_one_instant_are_not_timed_by_it(self):
        """whisper lost its place and put a whole sentence on the last instant of its window. The
        mark says nothing there; the offsets at least spread the words."""
        w = self._word(self.STACK, "goddamn")
        self.assertEqual((w["start_cs"], w["end_cs"]), (422477.0, 422499.0))

    def test_quick_speech_is_not_a_stack(self):
        rows = [(" and", 1000, 9900, 10000), (" what", 1010, 10000, 10100), (" he", 1020, 10100, 10200),
                (" said", 1032, 10200, 10320), (" was", 1044, 10320, 10440)]
        self.assertEqual(asr.stacked_runs([tok(*r) for r in rows]), [])

    def test_the_stack_is_named_so_it_can_be_heard_again(self):
        runs = asr.stacked_runs([tok(*r) for r in self.STACK])
        self.assertEqual(len(runs), 1)
        lo, hi = runs[0]
        self.assertLessEqual(lo, 422431)
        self.assertGreaterEqual(hi, 423256)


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


class InventedCreditTests(unittest.TestCase):
    def _left(self, text):
        words = [{"text": t, "start_cs": 10.0 * i, "end_cs": 10.0 * i + 8} for i, t in enumerate(text.split())]
        return " ".join(w["text"] for w in asr.without_credits(words))

    def test_a_credit_whisper_makes_up_over_a_quiet_stretch_is_not_said(self):
        """Drive and an episode both opened with one; a film without subtitles would have shown it."""
        self.assertEqual(self._left("Thank you. Transcription by CastingWords There's a town"), "Thank you. There's a town")
        self.assertEqual(self._left("No. Subtitles by the Amara.org community Go on."), "No. Go on.")
        self.assertEqual(self._left("Well. For more information, visit www.fema.gov Thank you."), "Well. Thank you.")

    def test_what_is_said_stays(self):
        for t in ("Is the transcription ready?", "Find us at www.shop.com today.", "For more information, visit the desk.",
                  "The subtitles by him are bad.", ""):
            self.assertEqual(self._left(t), t)

    def test_the_repaired_transcript_is_without_them(self):
        seg = {"offsets": {"from": 0, "to": 900}, "text": " Transcription by CastingWords", "tokens": [
            {"text": t, "offsets": {"from": 300 * i, "to": 300 * i + 200}, "p": 0.9, "t_dtw": 30 * i + 20}
            for i, t in enumerate((" Transcription", " by", " CastingWords"))]}
        words, report = asr.repair_loops({"transcription": [seg]}, "x.wav", "x")
        self.assertEqual((words, report["words_after"]), ([], 0))


class HearCutsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.wav, self.prefix = os.path.join(self.dir, "a.wav"), os.path.join(self.dir, "short")
        with open(self.wav, "wb") as f:
            f.write(b"sound")
        self.runs = []

    def _listen(self, wav, prefix, only=None, abort=None):
        self.runs.append(only)
        return [{"text": "at%d" % a, "start_cs": a + 10.0, "end_cs": a + 30.0} for a, _b in only], "ok"

    def test_each_cut_gets_its_own_words_and_no_two_of_one_run_overlap(self):
        """Heard in one run, a line in two cuts is a line said twice, and the loop filter takes it out."""
        cuts = [[500, 700], [100, 300], [150, 400], [300, 450]]
        got, _why = asr.hear_cuts(self.wav, cuts, self.prefix, listen=self._listen)
        self.assertEqual([[w["text"] for w in ws if w["text"] == "at%d" % a] for ws, (a, _b) in zip(got, cuts)],
                         [["at500"], ["at100"], ["at150"], ["at300"]])
        self.assertEqual(sorted(a for run in self.runs for a, _b in run), [100, 150, 300, 500])
        for run in self.runs:
            self.assertTrue(all(y[0] >= x[1] for x, y in zip(run, run[1:])), run)

    def test_what_was_heard_once_is_not_heard_again(self):
        first = asr.hear_cuts(self.wav, [[100, 300]], self.prefix, listen=self._listen)[0]
        self.assertEqual((asr.hear_cuts(self.wav, [[100, 300]], self.prefix, listen=self._listen)[0], len(self.runs)),
                         (first, 1))
        asr.hear_cuts(self.wav, [[100, 310]], self.prefix, listen=self._listen)
        self.assertEqual(len(self.runs), 2)

    def test_a_listen_that_failed_is_not_silence(self):
        got, why = asr.hear_cuts(self.wav, [[100, 300]], self.prefix, listen=lambda *a, **k: (None, "broken"))
        self.assertEqual((got, why), (None, "broken"))
        self.assertEqual(asr.hear_cuts(self.wav, [], self.prefix, listen=self._listen)[0], [])
        self.assertEqual(self.runs, [])


class LoopRepairTests(unittest.TestCase):
    """2026-10-07, Drive (2011): a looped stretch kept 11 words where the subtitles carry 206; heard
    again with the context reset it came back as 214."""

    def _doc(self, texts, step_ms=3000):
        return {"transcription": [
            {"text": t, "offsets": {"from": i * step_ms, "to": (i + 1) * step_ms},
             "tokens": [{"text": " " + t, "t_dtw": (i + 1) * step_ms // 10 - 10, "p": 0.9,
                         "offsets": {"from": i * step_ms, "to": (i + 1) * step_ms}}]}
            for i, t in enumerate(texts)]}

    def test_a_loop_becomes_one_region_from_its_head_to_its_last_copy(self):
        doc = self._doc(["before"] + ["see you"] * 8 + ["after"])
        segs = doc["transcription"]
        regions = asr.loop_regions(segs, asr.loop_clusters(segs))
        self.assertEqual(len(regions), 1)
        a, b = regions[0]
        self.assertTrue(a <= 300 and b >= 2700, regions)

    def test_one_line_looping_twice_far_apart_is_two_regions_not_one(self):
        """Review 2026-10-07: grouping by line alone spanned the real dialogue between two loops."""
        texts = ["see you"] * 6 + ["line %d" % i for i in range(40)] + ["see you"] * 6
        segs = self._doc(texts)["transcription"]
        regions = asr.loop_regions(segs, asr.loop_clusters(segs))
        self.assertEqual(len(regions), 2)
        self.assertLess(regions[0][1], regions[1][0])

    def test_the_looped_stretch_is_replaced_by_what_is_heard_again(self):
        doc = self._doc(["before"] + ["see you"] * 8 + ["after"])
        calls = []

        def hear(wav, a, b, prefix, prompt=None, max_context=None, abort=None):
            calls.append(max_context)
            return [{"text": "real", "start_cs": a + 150, "end_cs": a + 190, "prob": 0.9},
                    {"text": "dialogue", "start_cs": a + 200, "end_cs": a + 250, "prob": 0.9}], "ok"
        words, rep = asr.repair_loops(doc, "/a.wav", "/tmp/r", transcribe=hear)
        texts = [w["text"] for w in words]
        self.assertIn("real", texts)
        self.assertNotIn("see you", texts)
        self.assertEqual(calls, [0], "heard once, with the decoder's context reset")
        self.assertEqual((rep["regions"], rep["reheard"], rep["failed"]), (1, 1, 0))

    def test_a_failed_rehearing_leaves_the_filtered_words(self):
        doc = self._doc(["before"] + ["see you"] * 8 + ["after"])
        words, rep = asr.repair_loops(doc, "/a.wav", "/tmp/r", transcribe=lambda *a, **k: (None, "x"))
        self.assertEqual(rep["failed"], 1)
        self.assertEqual([w["text"] for w in words].count("see you"), 1, "the loop's head stays")

    def test_a_stretch_with_its_words_on_one_instant_is_heard_again_too(self):
        """Pulp Fiction, 2026-12-28: 1,405 words outside any loop sat on 82 instants, 29 of them
        swear words, each muted wherever the instant happened to be."""
        doc = self._doc(["before", "one", "two", "three", "four", "after"], step_ms=1000)
        for seg in doc["transcription"][1:5]:
            seg["tokens"][0]["t_dtw"] = 480
        asked = []

        def hear(wav, a, b, prefix, prompt=None, max_context=None, abort=None):
            asked.append((a, b))
            return ([{"text": "Before,", "start_cs": 60.0, "end_cs": 100.0, "prob": 0.9}]
                    + [{"text": t, "start_cs": 120.0 + 80 * i, "end_cs": 150.0 + 80 * i, "prob": 0.9}
                       for i, t in enumerate(("one", "two", "three", "four"))]
                    + [{"text": "after", "start_cs": 505.0, "end_cs": 545.0, "prob": 0.9}]), "ok"
        words, rep = asr.repair_loops(doc, "/a.wav", "/tmp/r", transcribe=hear)
        self.assertEqual((rep["regions"], rep["stacked"], rep["reheard"]), (1, 1, 1))
        (a, b), = asked
        self.assertTrue(a <= 100 and b >= 480, asked)
        self.assertEqual([w["text"] for w in words], ["before", "one", "two", "three", "four", "after"])
        self.assertEqual(words[2]["start_cs"], 200.0)

    def test_no_loop_no_whisper(self):
        words, rep = asr.repair_loops(self._doc(["a", "b"]), "/a.wav", "/tmp/r",
                                      transcribe=lambda *a, **k: self.fail("heard"))
        self.assertEqual(rep["regions"], 0)

    def test_a_window_is_cut_on_the_films_clock(self):
        import tempfile, wave
        d = tempfile.mkdtemp()
        src, dst = d + "/a.wav", d + "/b.wav"
        with wave.open(src, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 16000 * 3)
        off = asr.cut_wav(src, dst, 100, 250)
        with wave.open(dst, "rb") as r:
            self.assertEqual(r.getnframes(), 24000)
        self.assertEqual(off, 100.0)

    def test_the_prompt_and_context_flags_reach_whisper(self):
        argv = asr.build_transcribe_command("w", "m", "a.wav", "o", prompt="Get the hell out", max_context=0)
        self.assertEqual(argv[argv.index("--prompt") + 1], "Get the hell out")
        self.assertEqual(argv[argv.index("-mc") + 1], "0")
        self.assertIn("-nfa", argv)


class SessionTests(unittest.TestCase):
    """whisper is ENDED when a local AI session starts and run again after it (promised to the
    Ally's chat 2026-12-28: a frozen whisper kept 1.9 GB and the chat's model stopped
    mid-answer). The fake below is a real process, so the pause really ends something."""

    def setUp(self):
        import os, shutil, tempfile, wave
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.wav, self.model = self.d + "/a.wav", self.d + "/m.bin"
        open(self.model, "w").close()
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x20" * 16000 * 10)
        # The first run says it has begun and hangs; every later one answers.
        self.whisper = self.d + "/whisper"
        with open(self.whisper, "w") as f:
            f.write("""#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = -of ] && out="$2"; [ "$1" = -f ] && in="$2"; shift; done
out="${out:-$in}"
echo run >> %s/runs
[ $(wc -l < %s/runs) -gt 1 ] || { touch %s/begun; exec sleep 30; }
cat > "$out.json" <<'J'
{"transcription": [{"text": "hello", "offsets": {"from": 0, "to": 800}, "tokens": [
 {"text": " hello", "t_dtw": 20, "p": 0.9, "offsets": {"from": 0, "to": 800}}]}]}
J
""" % (self.d, self.d, self.d))
        os.chmod(self.whisper, 0o755)
        # card.take without the real card: it waits while the engine is paused, like the real one.
        import threading
        self.held = threading.Event()
        self.held.set()
        self.asked = []
        real = _TAKE
        self.addCleanup(setattr, card, "take", card.take)

        def take(need, **k):
            self.asked.append(need)
            return real(need, **dict(k, say=lambda _t: None, sleep=lambda _s: self.unpause(),
                                     in_session=lambda: False, lock=card.Hold,
                                     setting=lambda: True))
        card.take = take
        self.addCleanup(asr.procs.unfreeze)

    def unpause(self):
        # Never while freeze() is still at work in the other thread: the engine calls the two
        # from one, and a child started in between would be stopped with nobody to continue it.
        self.paused_for = getattr(self, "paused_for", 0) + 1
        if self.paused_for >= 3 and self.held.wait(20):
            asr.procs.unfreeze()

    def runs(self):
        with open(self.d + "/runs") as f:
            return len(f.readlines())

    def pause_once_it_has_begun(self):
        import os, threading, time

        self.held.clear()

        def go():
            until = time.monotonic() + 20
            while not os.path.exists(self.d + "/begun") and time.monotonic() < until:
                time.sleep(0.02)
            asr.procs.freeze()
            self.held.set()
        t = threading.Thread(target=go)
        t.start()
        self.addCleanup(t.join)

    def test_a_transcription_ended_by_a_session_is_run_again_after_it(self):
        self.pause_once_it_has_begun()
        words, why = asr.transcribe(self.wav, self.d + "/out", model=self.model,
                                    whisper=self.whisper, timeout=20)
        self.assertEqual([w["text"] for w in words or []], ["hello"], why)
        self.assertEqual(self.runs(), 2)
        self.assertGreaterEqual(self.paused_for, 3, "it did not wait for the session to end")

    def test_so_is_a_stretch_heard_on_its_own(self):
        self.pause_once_it_has_begun()
        words, why = asr.transcribe_window(self.wav, 100, 300, self.d + "/w", model=self.model,
                                           whisper=self.whisper, timeout=20)
        self.assertEqual([w["text"] for w in words or []], ["hello"], why)
        self.assertEqual(self.runs(), 2)

    def test_whisper_is_not_started_into_a_session(self):
        asr.procs.freeze()
        open(self.d + "/runs", "w").write("run\n")
        words, _why = asr.transcribe_window(self.wav, 100, 300, self.d + "/w", model=self.model,
                                            whisper=self.whisper, timeout=20)
        self.assertEqual([w["text"] for w in words or []], ["hello"])
        self.assertEqual(self.runs(), 2, "it was started while the session was on")

    def test_a_film_taken_off_the_queue_while_it_waits_is_cancelled(self):
        import threading
        gone = threading.Event()
        gone.set()
        asr.procs.freeze()
        self.assertEqual(asr.transcribe(self.wav, self.d + "/out", model=self.model,
                                        whisper=self.whisper, abort=gone),
                         (None, asr.cancel.REASON))


class CutTests(unittest.TestCase):
    """The film is heard in cuts, each on its own (2026-12-28). In one run whisper carries what it
    wrote into the next half minute, and on two films it lost its place for 50 and 60 minutes: one
    line written over and over, or a sentence with every word on one instant. Drive's subtitle
    words heard: 66% in one run, 89% in cuts."""

    RATE = 16000

    def setUp(self):
        import os, shutil, tempfile
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.model = self.d + "/m.bin"
        open(self.model, "w").close()
        # Answers "hello" for every -f it is given, and says so. Told to, it hangs after the first.
        self.whisper = self.d + "/whisper"
        with open(self.whisper, "w") as f:
            f.write("""#!/bin/sh
echo "$@" >> %(d)s/asked
while [ $# -gt 0 ]; do
  if [ "$1" = -f ]; then
    echo "$2" >> %(d)s/heard
    cat > "$2.json" <<'J'
{"transcription": [{"text": "hello", "offsets": {"from": 0, "to": 800}, "tokens": [
 {"text": " hello", "t_dtw": 60, "p": 0.9, "offsets": {"from": 0, "to": 800}}]}]}
J
    echo 'whisper_print_progress_callback: progress = 100%%' 1>&2
    if [ -e %(d)s/hang ]; then rm %(d)s/hang; touch %(d)s/begun; exec sleep 30; fi
    if [ -e %(d)s/wait ]; then while [ ! -e %(d)s/told ]; do sleep 0.02; done; rm %(d)s/told; fi
  fi
  shift
done
""" % {"d": self.d})
        os.chmod(self.whisper, 0o755)

    def _wav(self, seconds, quiet=()):
        """A steady tone with a dip of 0.4 s at each second in `quiet`."""
        import wave
        import numpy as np
        t = np.arange(int(seconds * self.RATE))
        x = 8000 * np.sin(2 * np.pi * 220 * t / float(self.RATE))
        for q in quiet:
            x[int((q - 0.2) * self.RATE):int((q + 0.2) * self.RATE)] = 0
        path = self.d + "/a.wav"
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(x.astype("<i2").tobytes())
        return path

    def _hear(self, wav, **kw):
        return asr.transcribe(wav, self.d + "/out", model=self.model, whisper=self.whisper,
                              timeout=20, **kw)

    def _lines(self, name):
        with open(self.d + "/" + name) as f:
            return f.read().splitlines()

    def _once_begun(self, do):
        """Let whisper hang after its first cut, and call `do` when it does."""
        import os, threading, time
        open(self.d + "/hang", "w").close()

        def go():
            until = time.monotonic() + 20
            while not os.path.exists(self.d + "/begun") and time.monotonic() < until:
                time.sleep(0.02)
            do()
        t = threading.Thread(target=go)
        t.start()
        self.addCleanup(t.join)

    def test_a_second_hearing_is_cut_at_other_places(self):
        """The last listen: what whisper misheard once for where the cut fell it must not mishear
        again. The quietest places are taken, and the next quietest."""
        wav = self._wav(70, quiet=(18, 22, 43, 47))
        first = [a for a, _b, _l in asr.cut_spans(wav)][1:]
        spans = asr.cut_spans(wav, apart=first)
        self.assertTrue(first and len(spans) > 1)
        for a, _b, _loud in spans[1:]:
            self.assertGreaterEqual(min(abs(a - f) for f in first), asr.APART_CS)
        self.assertEqual((spans[0][0], [b for _a, b, _l in spans[:-1]]), (0.0, [a for a, _b, _l in spans[1:]]))
        self.assertTrue(all(b - a <= asr.CUT_MAX_CS for a, b, _l in spans))
        self.assertEqual(asr.cut_spans(wav, apart=()), asr.cut_spans(wav))

    def test_only_some_places_can_be_heard_again(self):
        import json
        wav = self._wav(70, quiet=(22, 47))
        words, _why = self._hear(wav, only=[[2200, 4700]])
        self.assertEqual([w["mark_cs"] for w in words], [2260])         # on the film's clock
        self.assertEqual(len(self._lines("heard")), 1)
        with open(self.d + "/out.json") as f:
            self.assertEqual(json.load(f)["cuts"], [[2200, 4700]])
        self.assertEqual(self._hear(wav, only=[])[0], [])

    def _answers(self, doc):
        """whisper says `doc` of every cut."""
        with open(self.whisper) as f:
            body = f.read()
        head, tail = body.split("<<'J'\n")[0], body.split("\nJ\n")[1]
        with open(self.whisper, "w") as f:
            f.write(head + "<<'J'\n" + doc + "\nJ\n" + tail)

    def test_places_where_nobody_speaks_are_heard_and_not_failed(self):
        """The last listen hears a cut again whose one word it had muted: nothing said there is the
        answer it hopes for, and it stopped the film."""
        self._answers('{"transcription": []}')
        wav = self._wav(70, quiet=(22, 47))
        words, why = self._hear(wav, only=[[2200, 4700]])
        self.assertEqual(words, [], why)
        self.assertTrue(os.path.exists(self.d + "/out.json"))
        self.assertFalse(os.path.exists(self.d + "/out.cuts"))
        self.assertIsNone(self._hear(wav)[0], "a whole film with no word in it is still no transcript")

    def test_places_heard_without_the_marks_are_words_all_the_same(self):
        """One cut that breaks whisper's DTW filter, heard alone, has no marks at all: that says
        nothing about how whisper was run."""
        with open(self.whisper) as f:
            body = f.read()
        with open(self.whisper, "w") as f:
            f.write(body.replace("while [ $# -gt 0 ]", 'case " $* " in *" -dtw "*) exit 134;; esac\n'
                                                       "while [ $# -gt 0 ]", 1).replace('"t_dtw": 60', '"t_dtw": -1'))
        words, why = self._hear(self._wav(70, quiet=(22, 47)), only=[[2200, 4700]])
        self.assertEqual([(w["text"], w["start_cs"]) for w in words or []], [("hello", 2200.0)], why)

    def test_marks_that_were_asked_for_and_are_missing_still_fail(self):
        with open(self.whisper) as f:
            body = f.read()
        with open(self.whisper, "w") as f:
            f.write(body.replace('"t_dtw": 60', '"t_dtw": -1'))
        words, why = self._hear(self._wav(70, quiet=(22, 47)), only=[[2200, 4700]])
        self.assertIsNone(words)
        self.assertIn("t_dtw", why)

    def test_a_place_after_the_end_of_the_sound_is_silent(self):
        """A subtitle can stand after the sound has ended (one film's sound stops 51 s before its
        picture): the scan stopped there with a wave.Error."""
        wav = self._wav(20)
        self.assertEqual(self._hear(wav, only=[[2500, 2700]])[0], [])
        words, _why = asr.transcribe_window(wav, 2500, 2700, self.d + "/w", model=self.model,
                                            whisper=self.whisper)
        self.assertEqual(words, [])

    def test_a_sound_file_that_is_none_is_said_and_not_raised(self):
        wav = self._wav(20)
        with open(wav, "wb") as f:
            f.write(b"RIFFnothing of the sort, but long enough to be read")
        for words, why in (self._hear(wav), self._hear(wav, only=[[100, 300]]),
                           asr.transcribe_window(wav, 100, 300, self.d + "/w", model=self.model,
                                                 whisper=self.whisper)):
            self.assertIsNone(words)
            self.assertIn("could not cut", why)

    def test_the_cuts_cover_the_film_and_fall_where_it_is_quiet(self):
        spans = asr.cut_spans(self._wav(70, quiet=(22, 47)))
        self.assertEqual(spans[0][0], 0.0)
        self.assertAlmostEqual(spans[-1][1], 7000.0, delta=2)
        for (_a, b, _l), (c, _d, _m) in zip(spans, spans[1:]):
            self.assertEqual(b, c)
        self.assertAlmostEqual(spans[0][1], 2200, delta=20)
        self.assertAlmostEqual(spans[1][1], 4700, delta=20)
        self.assertLessEqual(max(b - a for a, b, _l in spans), asr.CUT_MAX_CS + 2)

    def test_a_film_shorter_than_a_cut_is_one(self):
        self.assertEqual(len(asr.cut_spans(self._wav(9))), 1)

    def test_words_come_back_on_the_films_clock(self):
        words, why = self._hear(self._wav(70, quiet=(22, 47)))
        self.assertEqual([w["text"] for w in words or []], ["hello"] * 3, why)
        for w, at in zip(words, (0, 2200, 4700)):
            self.assertAlmostEqual(w["end_cs"], at + 60 + asr.WORD_TAIL_CS, delta=20)
        with open(self.d + "/out.json") as f:
            doc = json.load(f)
        self.assertEqual(asr.words_from_doc(doc)[0], words)

    def test_nothing_is_carried_from_one_cut_into_the_next(self):
        self._hear(self._wav(70))
        for line in self._lines("asked"):
            args = line.split()
            self.assertEqual(args[args.index("-mc") + 1], "0")
            self.assertIn("-nfa", args)

    def test_sound_after_the_last_frame_is_not_heard(self):
        """Pulp Fiction's sound runs a quarter of an hour past its picture."""
        words, _why = self._hear(self._wav(120, quiet=(22, 47)), until_cs=4600)
        self.assertEqual(len(words), 2)

    def test_it_says_how_far_it_has_got(self):
        """The stand-in waits after each cut until it was told of: three cuts done before anyone
        looked (a busy machine) are one step, and rightly so."""
        seen = []

        def told(pct):
            seen.append(pct)
            open(self.d + "/told", "w").close()
        open(self.d + "/wait", "w").close()
        self._hear(self._wav(70, quiet=(22, 47)), on_progress=told)
        self.assertEqual(seen[-1], 100)
        self.assertEqual(seen, sorted(seen))
        self.assertGreater(len(set(seen)), 2)

    def test_a_session_costs_the_cut_it_ended_and_not_the_film(self):
        import time
        self.addCleanup(asr.procs.unfreeze)

        def session():
            asr.procs.freeze()
            asr.procs.unfreeze()
        waited = []

        def take(_need, **_k):          # the real one waits here until the session is over
            while asr.procs.frozen():
                waited.append(1)
                time.sleep(0.02)
            return card.Hold(), ""
        self.addCleanup(setattr, card, "take", card.take)
        card.take = take
        self._once_begun(session)
        words, why = self._hear(self._wav(70, quiet=(22, 47)))
        self.assertEqual(len(words or []), 3, why)
        self.assertEqual(len(self._lines("asked")), 2)
        heard = self._lines("heard")
        self.assertEqual(len(heard), len(set(heard)), "a cut already heard was heard again")

    def test_a_run_that_was_killed_goes_on_where_it_stopped(self):
        import threading
        wav, gone = self._wav(70, quiet=(22, 47)), threading.Event()
        self._once_begun(gone.set)
        self.assertEqual(self._hear(wav, abort=gone), (None, asr.cancel.REASON))
        words, why = self._hear(wav)
        self.assertEqual(len(words or []), 3, why)
        heard = self._lines("heard")
        self.assertEqual(len(heard), len(set(heard)))

    def test_but_never_from_another_films_cuts(self):
        import threading
        gone = threading.Event()
        self._once_begun(gone.set)
        self._hear(self._wav(70, quiet=(22, 47)), abort=gone)
        words, _why = self._hear(self._wav(71, quiet=(22, 47)))
        self.assertEqual(len(words), 3)
        self.assertEqual(len(self._lines("heard")), 4)

    def test_a_cut_that_breaks_whisper_is_heard_without_the_marks(self):
        """MEASURED 2026-12-28 on whisper.cpp 1.9.4: a line it takes for under 0.15 s ("Thank you."
        over a silent studio logo) aborts the process inside its own DTW filter, and with it every
        cut that was still to come."""
        with open(self.whisper) as f:
            body = f.read()
        with open(self.whisper, "w") as f:
            f.write(body.replace('  if [ "$1" = -f ]; then\n',
                                 '  if [ "$1" = -f ]; then\n'
                                 '    case "$2 $all" in *c00001*" -dtw "*) echo ASSERT 1>&2; exit 134;; esac\n')
                    .replace("while [ $# -gt 0 ]", 'all=" $* "; while [ $# -gt 0 ]', 1))
        words, why = self._hear(self._wav(70, quiet=(22, 47)))
        self.assertEqual(len(words or []), 3, why)
        heard = self._lines("heard")
        self.assertEqual(len(heard), len(set(heard)))

    def test_every_cut_is_as_loud_as_the_next(self):
        """Drive, 1,184 subtitle lines: 37 had nothing heard near them as mixed, 18 with every
        cut brought to the same peak."""
        import wave
        import numpy as np
        wav = self._wav(10)
        with wave.open(wav, "rb") as r:
            quiet = (np.frombuffer(r.readframes(r.getnframes()), "<i2") // 20).astype("<i2")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(quiet.tobytes())
        at = asr.cut_wav(wav, self.d + "/b.wav", 200, 400, even=True)
        with wave.open(self.d + "/b.wav", "rb") as r:
            got = np.abs(np.frombuffer(r.readframes(r.getnframes()), "<i2").astype(int))
        self.assertEqual((at, len(got)), (200.0, 2 * self.RATE))
        self.assertGreater(got.max(), 9000)
        self.assertLess(got.max(), 32767)

    def test_a_stretch_heard_again_is_as_loud_too(self):
        import wave
        import numpy as np
        wav = self._wav(10)
        asr.transcribe_window(wav, 200, 400, self.d + "/w", model=self.model, whisper=self.whisper)
        with wave.open(self.d + "/w.wav", "rb") as r:
            got = np.abs(np.frombuffer(r.readframes(r.getnframes()), "<i2").astype(int))
        self.assertGreater(got.max(), 28000)

    def test_a_cut_with_no_sound_in_it_is_not_asked_about(self):
        """Made louder, the hiss of an empty stretch comes back as "Thank you."."""
        import wave
        with wave.open(self._wav(10), "rb") as r:
            tone = r.readframes(r.getnframes())
        with wave.open(self.d + "/a.wav", "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(b"\x03\x00" * self.RATE * 20 + tone)
        words, why = self._hear(self.d + "/a.wav")
        n = len(asr.cut_spans(self.d + "/a.wav"))
        self.assertGreater(n, 1, why)
        self.assertEqual(len(self._lines("heard")), n - 1)
        self.assertEqual(len(words), n - 1)

    def test_a_transcript_heard_in_one_run_is_not_taken_over(self):
        """A film scanned before the cuts is heard again: its transcript is the one with the loops."""
        import os
        import pass1
        wav = self._wav(70, quiet=(22, 47))
        self._hear(wav)
        path = self.d + "/out.json"
        self.assertTrue(pass1._transcript_on_disk(path, wav))
        with open(path) as f:
            doc = json.load(f)
        del doc["cuts"]
        with open(path, "w") as f:
            json.dump(doc, f)
        self.assertFalse(pass1._transcript_on_disk(path, wav))

    def test_nothing_is_left_behind(self):
        import os
        self._hear(self._wav(70))
        self.assertEqual([n for n in os.listdir(self.d) if "cut" in n], [])

    def test_a_cut_with_no_answer_fails_the_transcript(self):
        """Half a minute of a film with no words in it must never pass for a silent one."""
        with open(self.whisper, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        words, why = self._hear(self._wav(70))
        self.assertIsNone(words)
        self.assertIn("cut", why)


class WindowMemoryTests(unittest.TestCase):
    """A stretch of a film's sound heard once is not heard again (2026-12-28). MEASURED on the
    Ally: every Start of a film already scanned heard the same 15 looped stretches and the
    same subtitle lines again, 4 to 14 minutes each time, for the answer it had."""

    def setUp(self):
        import tempfile, wave
        self.d = tempfile.mkdtemp()
        self.wav = self.d + "/audio.wav"
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 16000 * 30)
        self.model = self.d + "/model.bin"
        with open(self.model, "wb") as f:
            f.write(b"m" * 10)
        self.runs = []
        self._run = asr.procs.run_capture
        asr.procs.run_capture = self.fake_run
        self.addCleanup(setattr, asr.procs, "run_capture", self._run)
        self.say = "hello"

    def fake_run(self, cmd, timeout=None, abort=None, **_k):
        import json
        self.runs.append(cmd)
        doc = {"transcription": [{"text": self.say, "offsets": {"from": 0, "to": 800},
                                  "tokens": [{"text": " " + self.say, "t_dtw": 20, "p": 0.9,
                                              "offsets": {"from": 0, "to": 800}}]}]}
        with open(cmd[cmd.index("-of") + 1] + ".json", "w") as f:
            json.dump(doc, f)
        return asr.procs.Result(0, "", "")

    def hear(self, memory, a=500, b=900, **k):
        return asr.transcribe_window(self.wav, a, b, self.d + "/w", model=self.model,
                                     whisper="whisper", memory=memory, **k)

    def memory(self):
        return asr.WindowMemory(self.d + "/subs/windows.json", self.wav, self.model, "whisper")

    def test_whispers_own_mark_is_moved_to_the_films_clock_with_the_word(self):
        """A looped stretch heard again kept marks counted from its own start: "what" at 51.12 s
        was marked at 1.12 (Pulp Fiction, 2026-12-28)."""
        for m in (None, self.memory()):
            for _again in range(2):
                w = self.hear(m)[0][0]
                self.assertEqual(w["mark_cs"], 520.0)
                self.assertGreaterEqual(w["mark_cs"], w["start_cs"])

    def test_a_command_can_be_listened_to_on_either_pipe(self):
        got = []
        asr.procs.run_capture = lambda cmd, **k: (got.append(sorted(k)), asr.procs.Result(0, "", ""))[1]
        asr._listen(["x"])
        asr._listen(["x"], on_stdout=print)
        self.assertNotIn("on_stdout", got[0])
        self.assertIn("on_stdout", got[1])

    def test_god_damn_is_one_word_however_it_is_written(self):
        """whisper writes it apart now and then (8 times in Pulp Fiction). Apart it is two mild words: PG
        muted the first half, PG-13 nothing, and "Goddamn" is muted at both."""
        def said(*texts):
            rows = [(t, 100 + 30 * i, 300 * i, 300 * i + 200, 0.9 - 0.1 * i) for i, t in enumerate(texts)]
            return asr.words_from_tokens(rows)
        lx = asr.lexicon.load(None)[0]
        for texts, whole in (((" God", " damn", " it"), "Goddamn"), ((" god", " dam", "mit."), "goddammit."),
                             ((" God", " damned"), "Goddamned")):
            words = said(*texts)
            self.assertEqual(words[0]["text"], whole)
            self.assertEqual([r[2:4] for r in lx.flagged(words, "PG-13")], [("deity", 3)])
        whole, apart = said(" God", " damn", " it")[0], said(" God", " dear", " it")
        self.assertEqual((whole["start_cs"], whole["end_cs"], whole["mark_cs"], whole["prob"]),
                         (apart[0]["start_cs"], apart[1]["end_cs"], apart[1]["mark_cs"], apart[1]["prob"]))
        for texts in ((" God,", " damn", " it"), (" God", " bless"), (" Oh", " damn"), (" God.", " Damn.")):
            self.assertEqual([w["text"] for w in said(*texts)], [t.strip() for t in texts])

    def test_a_stretch_heard_once_is_not_heard_again(self):
        m = self.memory()
        first, _why = self.hear(m)
        self.say = "something else"            # whisper would answer differently now
        again, why = self.hear(m)
        self.assertEqual(len(self.runs), 1)
        self.assertEqual(again, first)
        self.assertEqual(first[0]["text"], "hello")
        self.assertGreaterEqual(first[0]["start_cs"], 500, "on the film's clock")
        self.assertIn("remembered", why)

    def test_it_is_remembered_by_the_next_run_of_the_engine(self):
        self.hear(self.memory())
        got, _why = self.hear(self.memory())
        self.assertEqual(len(self.runs), 1)
        self.assertEqual(got[0]["text"], "hello")

    def test_another_stretch_another_prompt_or_another_context_is_heard(self):
        m = self.memory()
        self.hear(m)
        self.hear(m, a=500, b=901)
        self.hear(m, prompt="Get out")
        self.hear(m, max_context=0)
        self.hear(m, prompt="Get out")         # and each of those once
        self.assertEqual(len(self.runs), 4)

    def test_without_a_memory_every_call_is_heard(self):
        self.hear(None)
        self.hear(None)
        self.assertEqual(len(self.runs), 2)

    def test_another_sound_file_or_another_model_starts_from_nothing(self):
        import wave
        self.hear(self.memory())
        with open(self.model, "wb") as f:
            f.write(b"m" * 11)
        self.hear(self.memory())
        self.assertEqual(len(self.runs), 2, "a different model")
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 16000 * 31)
        self.hear(self.memory())
        self.assertEqual(len(self.runs), 3, "a different sound file")

    def test_the_answer_of_an_earlier_run_is_never_taken_for_this_one(self):
        """whisper says nothing of a sound it cannot read, and ends well: what lay there from the
        run before (another line's words) was read as the answer."""
        import json
        with open(self.d + "/w.json", "w") as f:
            json.dump({"transcription": [{"text": "old", "offsets": {"from": 0, "to": 800}, "tokens": [
                {"text": " old", "t_dtw": 20, "p": 0.9, "offsets": {"from": 0, "to": 800}}]}]}, f)
        asr.procs.run_capture = lambda cmd, **_k: asr.procs.Result(0, "", "")
        self.assertIsNone(self.hear(None)[0])

    def test_a_failure_is_never_remembered(self):
        m = self.memory()

        def fails(cmd, timeout=None, abort=None, **_k):
            self.runs.append(cmd)
            return asr.procs.Result(1, "", "")
        asr.procs.run_capture = fails
        self.assertEqual(self.hear(m)[0], None)
        asr.procs.run_capture = self.fake_run
        self.assertEqual(self.hear(m)[0][0]["text"], "hello")
        self.assertEqual(len(self.runs), 2)

    def test_a_broken_memory_file_is_an_empty_one(self):
        import os
        os.makedirs(self.d + "/subs")
        with open(self.d + "/subs/windows.json", "w") as f:
            f.write("{not json")
        m = self.memory()
        self.assertEqual(self.hear(m)[0][0]["text"], "hello")
        self.assertEqual(len(self.runs), 1)
        self.assertEqual(self.hear(self.memory())[0][0]["text"], "hello")
        self.assertEqual(len(self.runs), 1)

    def test_the_scan_gets_one_listener_that_remembers(self):
        """pass1 hands this to the loop repair, the subtitle refinement and the second listen
        for marked words: the three places a stretch is heard again."""
        hear = asr.remembering(self.d + "/subs/windows.json", self.wav, model=self.model,
                               whisper="whisper")
        first, _why = hear(self.wav, 500, 900, self.d + "/w", max_context=0)
        again, _why = hear(self.wav, 500, 900, self.d + "/other-prefix", max_context=0)
        self.assertEqual(len(self.runs), 1)
        self.assertEqual(again, first)
        # the next run of the engine makes a new one over the same file
        hear2 = asr.remembering(self.d + "/subs/windows.json", self.wav, model=self.model,
                                whisper="whisper")
        self.assertEqual(hear2(self.wav, 500, 900, self.d + "/w", max_context=0)[0], first)
        self.assertEqual(len(self.runs), 1)
        # it is a memory of ONE sound file: another is heard, and not remembered under it
        other = self.d + "/other.wav"
        import shutil
        shutil.copy(self.wav, other)
        hear2(other, 500, 900, self.d + "/w", max_context=0)
        hear2(other, 500, 900, self.d + "/w", max_context=0)
        self.assertEqual(len(self.runs), 3)

    def test_the_key_is_what_whisper_is_asked(self):
        k = asr.window_key
        self.assertEqual(k(500, 900, None, None), k(500.0, 900.0, None, None))
        self.assertNotEqual(k(500, 900, None, None), k(500, 900, None, 0))
        self.assertNotEqual(k(500, 900, "a", 0), k(500, 900, "b", 0))
        # the prompt is cut where the command cuts it
        self.assertEqual(k(500, 900, "x" * 400, 0), k(500, 900, "x" * 500, 0))


if __name__ == "__main__":
    unittest.main()


class HallucinatedLoopTests(unittest.TestCase):
    """Measured on Werewolf by Night (2022): of 232 transcript segments, "there can be peace with
    you." appeared 42 times, "there can be peace without blood." 40 times across two
    capitalisations, and an Italian line 16 times — 44% of the transcript, invented by a decoder
    that had lost the audio during the film's long non-speech passages."""

    def _doc(self, texts):
        return {"transcription": [
            {"text": t, "offsets": {"from": i * 30000, "to": (i + 1) * 30000},
             "tokens": [{"text": t, "t_dtw": i * 3000, "p": 0.9,
                         "offsets": {"from": i * 30000, "to": (i + 1) * 30000}}]}
            for i, t in enumerate(texts)]}

    def test_a_looped_phrase_is_removed_but_its_first_copy_stays(self):
        """The first copy stays (2026-10-07): a loop is usually Whisper repeating something it really
        heard, and on Drive the dropped seed was a real line with a real word in it."""
        doc = self._doc(["real line"] + ["looped line"] * 20 + ["another real line"])
        out, dropped, phrases = asr.drop_hallucinated_loops(doc)
        self.assertEqual(dropped, 19)
        self.assertEqual([s["text"] for s in out["transcription"]],
                         ["real line", "looped line", "another real line"])
        self.assertEqual(phrases[0][1], 19)

    def test_two_capitalisations_of_one_hallucination_count_as_one_phrase(self):
        """The same loop came back as both "There can be peace without blood." and "there can be
        peace without blood.", twenty times each; a case-sensitive count saw two phrases of twenty
        rather than one of forty."""
        doc = self._doc(["There can be peace."] * 10 + ["there can be peace."] * 10)
        _out, dropped, phrases = asr.drop_hallucinated_loops(doc)
        self.assertEqual(dropped, 19)
        self.assertEqual(len(phrases), 1)

    def test_genuinely_repeated_dialogue_is_KEPT(self):
        """A chant, a refrain, a name called across a room. Four identical segments are dialogue;
        the fifth is where a line stops being speech."""
        doc = self._doc(["stop"] * 4 + ["other"])
        _out, dropped, _p = asr.drop_hallucinated_loops(doc)
        self.assertEqual(dropped, 0)

    def test_a_transcript_with_no_loops_is_returned_unchanged(self):
        doc = self._doc(["a", "b", "c"])
        out, dropped, phrases = asr.drop_hallucinated_loops(doc)
        self.assertEqual((dropped, phrases), (0, []))
        self.assertIs(out, doc)

    def test_the_input_document_is_not_mutated(self):
        doc = self._doc(["x"] * 10)
        asr.drop_hallucinated_loops(doc)
        self.assertEqual(len(doc["transcription"]), 10)

    def test_dropping_a_loop_does_not_lose_the_words_around_it(self):
        doc = self._doc(["fuck this"] + ["we'll be right back"] * 30)
        out, dropped, _p = asr.drop_hallucinated_loops(doc)
        self.assertEqual(dropped, 29)
        self.assertIn("fuck this", [s["text"] for s in out["transcription"]])

    def test_a_line_repeated_far_apart_is_dialogue_not_a_loop(self):
        """Drive (2011): "yeah" at six points over half an hour was dropped by the old whole-film
        count — and with it every real word said more than four times in a film."""
        texts = []
        for k in range(8):
            texts += ["yeah"] + ["filler %d-%d" % (k, j) for j in range(7)]
        out, dropped, _p = asr.drop_hallucinated_loops(self._doc(texts))
        self.assertEqual(dropped, 0)

    def test_the_real_line_at_the_head_of_a_loop_survives(self):
        """Drive at 85:26: one real "What the f--- was that", looped four more times in fourteen
        seconds. The old rule dropped all five, so the word had no moment at all."""
        doc = self._doc(["before", "what the fuck was that"] + ["what the fuck was that"] * 4 + ["after"])
        out, dropped, _p = asr.drop_hallucinated_loops(doc)
        self.assertEqual(dropped, 4)
        self.assertEqual([s["text"] for s in out["transcription"]].count("what the fuck was that"), 1)

    def test_a_copy_the_subtitles_corroborate_is_kept(self):
        doc = self._doc(["no"] * 8)
        keep_third = lambda seg: seg["offsets"]["from"] == 2 * 30000
        out, dropped, _p = asr.drop_hallucinated_loops(doc, keep=keep_third)
        self.assertEqual(dropped, 6)
        self.assertEqual(len(out["transcription"]), 2)

    def test_an_empty_or_missing_transcript_is_handled(self):
        for bad in (None, {}, {"transcription": []}):
            out, dropped, phrases = asr.drop_hallucinated_loops(bad)
            self.assertEqual((dropped, phrases), (0, []))


class ImpossibleWordTimingTests(unittest.TestCase):
    """On Werewolf by Night (2022), in a passage of Italian dialogue where the English model was
    struggling, DTW returned "Oh," spanning 27.2 seconds, "my" 14.5 and "God." 15.0 — all
    overlapping each other, while the words on either side were a sane two seconds. The flagged
    word was "God.", and muting it as timed would have silenced fifteen seconds of film for one
    syllable, taking the dialogue around it with it."""

    def _w(self, text, start_cs, end_cs):
        return {"text": text, "start_cs": float(start_cs), "end_cs": float(end_cs)}

    def test_an_impossibly_long_word_is_capped(self):
        lo, hi = asr.mute_span_cs(self._w("God.", 48058, 49558))
        self.assertLessEqual(hi - lo, asr.MAX_WORD_CS + asr.PAD_BEFORE_CS + asr.PAD_AFTER_CS)

    def test_the_cap_keeps_the_END_of_the_word(self):
        """whisper marks where a word ENDS, and an uncertain alignment reaches back over the pause
        before it. See WordTimingTests for the count that settled which end is kept."""
        _lo, hi = asr.mute_span_cs(self._w("God.", 48058, 49558))
        self.assertAlmostEqual(hi, 49558 + asr.PAD_AFTER_CS)

    def test_an_ordinary_word_is_untouched(self):
        lo, hi = asr.mute_span_cs(self._w("damn", 1000, 1045))
        self.assertAlmostEqual(lo, 1000 - asr.PAD_BEFORE_CS)
        self.assertAlmostEqual(hi, 1045 + asr.PAD_AFTER_CS)

    def test_a_long_but_plausible_word_is_untouched(self):
        """A shouted, drawn-out word is real speech. The cap is generous so it survives."""
        lo, hi = asr.mute_span_cs(self._w("nooooo", 1000, 1200))
        self.assertAlmostEqual(hi, 1200 + asr.PAD_AFTER_CS)

    def test_capping_can_only_ever_mute_less(self):
        """The risk it carries is leaving the front of a long word audible. The risk it removes is
        silencing whole conversations."""
        w = self._w("x", 100, 5000)
        capped = asr.mute_span_cs(w)
        uncapped = asr.mute_span_cs(w, cap=None)
        self.assertGreater(capped[0], uncapped[0])
        self.assertEqual(capped[1], uncapped[1])

    def test_over_long_words_reports_the_alignment_quality(self):
        """So a film whose transcript is largely mis-timed can be recognised as such, rather than
        quietly producing mutes that are individually plausible and collectively wrong. Measured:
        74 of 766 words on that film, 9.7%."""
        words = [self._w("a", 0, 30), self._w("b", 100, 3100), self._w("c", 200, 240)]
        self.assertEqual([w["text"] for w in asr.over_long_words(words)], ["b"])
        self.assertEqual(asr.over_long_words([]), [])
