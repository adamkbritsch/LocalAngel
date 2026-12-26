"""The adjudication seam: what an AI may do to a film, and what it must not.

The guarantees under test are all versions of one sentence — an adjudicator can answer a card, and
cannot get a film rendered. It writes through the engine or not at all, a decision that renders
nothing is refused before it is sent, "unsure" writes no decision, and there is no tool that submits."""

import io
import json
import os
import shutil
import tempfile
import unittest

import adjudicate
import assets
import nudity_labels
import segmap


class _Resp(object):
    """The one method urllib's opener result needs here."""

    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()

    def read(self):
        return self._raw


class _Engine(object):
    """A fake engine that records what was posted to it. The real one is the only writer, so every
    test that would write goes through this and asserts on the request instead."""

    def __init__(self, payload=None, fail=None):
        self.requests = []
        self.payload = payload if payload is not None else {"ok": True, "reason": "1 moment(s) updated"}
        self.fail = fail

    def __call__(self, req, timeout=None):
        self.requests.append({"url": req.full_url, "body": json.loads(req.data.decode())})
        if self.fail:
            raise self.fail
        return _Resp(self.payload)


def a_map(tmp, moments=None, tier="PG"):
    sm = segmap.new_map("fp1", "A Film.mkv", 100.0, "24000/1001", 3840, 2160)
    sm["media"]["total_frames"] = 144000
    sm["media"]["active_area"] = (3840, 1606, 0, 277)
    sm["tier"] = tier
    sm["shots"] = [[0, 480], [480, 960]]
    sm["moments"] = moments if moments is not None else [_nudity(), _language()]
    segmap.save(sm, segmap.map_path(tmp, "fp1"))
    return sm


def _nudity(mid="m0", label="FEMALE_BREAST_EXPOSED", bucket="review", severity=4, conf=0.51,
            decision="pending"):
    m = segmap.new_moment(mid, "nudity", label, 100, 300, 0, severity=severity, confidence=conf,
                          bucket=bucket, coarse_boxes=[[0.4, 0.3, 0.1, 0.2]], suggested="black_box")
    m["decision"] = decision
    m["observations"] = [[100, 0.4, 0.3, 0.1, 0.2], [112, 0.41, 0.3, 0.1, 0.2]]
    m["shot_extended"] = True
    return m


def _language(mid="m1"):
    m = segmap.new_moment(mid, "language", "profanity", 600, 620, 1, severity=3, confidence=0.9,
                          bucket="review", suggested="mute")
    m["text"] = "a flagged word"
    return m


class LabelGlossaryTests(unittest.TestCase):
    def test_every_detector_label_has_a_meaning_and_no_invented_ones(self):
        """The glossary is what a model reads to know that FEMALE_BREAST_COVERED is a clothed chest.
        A label missing from it reads as "not a detector label", and an extra one would be a label
        name nobody can act on — the exact class of error the ORDER tuple exists to prevent."""
        self.assertEqual(sorted(adjudicate.LABEL_MEANING), sorted(nudity_labels.ORDER))


class PromptTests(unittest.TestCase):
    """docs/ADJUDICATION.md is the copy-paste briefing, and it is the quality ceiling on every verdict
    an AI records. A label missing from it is a label the adjudicator has to guess the meaning of."""

    def setUp(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.path = os.path.join(here, "docs", "ADJUDICATION.md")

    def test_the_briefing_names_every_detector_label(self):
        """The one way this document goes quietly wrong: the label set changes and the prompt keeps
        describing the old one, so a model reads a confident description of a label that no longer
        exists and none of the one that replaced it."""
        text = io.open(self.path, encoding="utf-8").read()
        for label in nudity_labels.ORDER:
            self.assertIn(label, text, label)

    def test_the_briefing_names_every_decision_the_tool_offers(self):
        """A decision the prompt does not explain is a decision the model will either avoid or use
        wrongly, and `unsure` is the one it most needs permission to use."""
        text = io.open(self.path, encoding="utf-8").read()
        for decision in adjudicate.DECISION_HELP:
            self.assertIn("`%s`" % decision, text, decision)

    def test_the_briefing_states_the_asymmetry_that_decides_everything(self):
        """If the model reads nothing else, it has to read that a miss is the only serious error."""
        text = io.open(self.path, encoding="utf-8").read().lower()
        self.assertIn("a false alarm costs one adjudication", text)


class TimecodeTests(unittest.TestCase):
    def test_the_timecode_comes_from_the_rational_rate(self):
        """24000/1001 and 23.976 disagree by a whole second about forty minutes in, and forty minutes
        in is exactly where somebody scrubbing to check a verdict by hand is looking."""
        self.assertEqual(adjudicate.timecode(86400, "24000/1001"), "01:00:03.600")
        self.assertEqual(adjudicate.timecode(86400, "24"), "01:00:00.000")

    def test_an_unusable_rate_is_None_rather_than_a_confident_zero(self):
        self.assertIsNone(adjudicate.timecode(100, None))


class GatingTests(unittest.TestCase):
    """The adjudicator must work exactly the set the render gate blocks on. A different set means it
    reports a film finished while segmap.ready_for_pass2 still refuses it."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_severe_low_confidence_moment_still_gates(self):
        """The hole this clause closes shipped once: a severity-5 detection at 0.20 confidence was
        filed low_confidence, never gated, never reviewed, and the family copy shipped with it fully
        visible while every gate reported green."""
        m = _nudity(bucket="low_confidence", severity=5, conf=0.2)
        self.assertTrue(adjudicate.gating(m, "PG"))
        sm = a_map(self.d, [m])
        self.assertFalse(segmap.ready_for_pass2(sm)[0])
        self.assertEqual([x.get("id") for x in adjudicate.select_moments(sm)], ["m0"])

    def test_a_moment_the_profile_already_answered_is_not_offered(self):
        """Covered nudity is not a finding at PG and the profile says so. Handing it to an
        adjudicator spends a verdict on work that was already done."""
        m = _nudity(label="FEMALE_BREAST_COVERED", severity=2, decision="doesnt_count")
        sm = a_map(self.d, [m])
        self.assertEqual(adjudicate.select_moments(sm), [])

    def test_the_film_row_reports_what_blocks_the_render_not_what_was_found(self):
        sm = a_map(self.d)
        row = adjudicate.film_row(sm)
        self.assertEqual((row["moments"], row["pending_gating"]), (2, 2))
        self.assertFalse(row["ready_for_render"])
        self.assertIn("undecided", row["blocking"])


class MomentRowTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.sm = a_map(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_it_never_offers_a_decision_the_category_cannot_render(self):
        """`mute` on a nudity moment silenced 16.7 seconds of dialogue and left the nudity fully
        visible, and every gate called the film ready (live-caught 2026-09-23). An adjudicator must
        not be able to reach that state from a list of options it was given."""
        nudity = adjudicate.moment_row(self.sm, self.sm["moments"][0])
        language = adjudicate.moment_row(self.sm, self.sm["moments"][1])
        self.assertNotIn("mute", nudity["allowed_decisions"])
        self.assertIn("black_box", nudity["allowed_decisions"])
        self.assertNotIn("black_box", language["allowed_decisions"])
        self.assertIn("mute", language["allowed_decisions"])

    def test_it_says_the_span_was_extended_to_its_shot(self):
        """A shot-extended moment's frames are mostly ones the detector never fired on, so a picture
        from the middle of it can honestly show nothing. Without this field that reads as a false
        positive."""
        self.assertTrue(adjudicate.moment_row(self.sm, self.sm["moments"][0])["shot_extended"])

    def test_it_carries_the_calibration_verdict_for_the_label(self):
        """The same label means different things under different calibrations: "review" says the
        evidence could not place a box on its own, which is exactly what the adjudicator is for."""
        cal = {"schema": 1, "mode": "recall", "labels": {
            "FEMALE_BREAST_EXPOSED": {"verdict": "review", "floor": 0.4, "why": "keeps all 47"}}}
        row = adjudicate.moment_row(self.sm, self.sm["moments"][0], cal)
        self.assertEqual(row["calibration"]["verdict"], "review")
        self.assertEqual(row["calibration"]["floor"], 0.4)

    def test_what_else_fired_in_the_same_frames_is_reported(self):
        """Two moments on one subject mean the detector saw it twice and the region is probably real;
        it is also how an adjudicator avoids answering one subject three different ways."""
        second = _nudity(mid="m2", label="BUTTOCKS_EXPOSED")
        sm = a_map(self.d, [_nudity(), second, _language()])
        row = adjudicate.evidence_row(sm, sm["moments"][0])
        self.assertEqual([x["id"] for x in row["in_same_frames"]], ["m2"])

    def test_the_crop_window_is_reported_so_a_reader_can_check_the_picture(self):
        row = adjudicate.evidence_row(self.sm, self.sm["moments"][0])
        self.assertEqual(len(row["crop_window_frame_fractions"]), 4)
        self.assertIsNone(adjudicate.evidence_row(self.sm, self.sm["moments"][1])
                          ["crop_window_frame_fractions"])


class PictureTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.frame = os.path.join(self.d, "m0_rep.jpg")
        with open(self.frame, "wb") as fh:
            fh.write(b"WHOLE-FRAME-BYTES")
        m = _nudity()
        m["review_assets"] = {"representative": self.frame, "filmstrip": [], "preview": None}
        self.sm = a_map(self.d, [m])

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _runner(self, ok=True, out_bytes=b"CROPPED-BYTES"):
        seen = {}

        class R(object):
            returncode = 0 if ok else 1
            stderr = b"" if ok else b"Invalid argument"

        def run(cmd, capture_output=False, timeout=None):
            seen["cmd"] = cmd
            if ok:
                with open(cmd[-1], "wb") as fh:
                    fh.write(out_bytes)
            return R()
        return run, seen

    def test_the_crop_is_what_goes_out_by_default(self):
        """More useful and less exposing than the whole frame: at 640 px wide a body part in a whole
        frame is a few dozen pixels, which is the regime where this detector's own recall collapses."""
        run, seen = self._runner()
        block, why = adjudicate.picture(self.sm, self.sm["moments"][0], run=run, ffmpeg="ffmpeg")
        self.assertEqual(why, "ok")
        self.assertEqual(block["type"], "image")
        self.assertIn("crop=", " ".join(seen["cmd"]))

    def test_the_crop_leaves_nothing_behind_on_disk(self):
        """An explicit crop cached beside the frames is a second copy of the material this tool exists
        to keep a person from having to look at."""
        run, seen = self._runner()
        adjudicate.picture(self.sm, self.sm["moments"][0], run=run, ffmpeg="ffmpeg")
        self.assertFalse(os.path.exists(seen["cmd"][-1]))

    def test_a_failed_crop_sends_NO_image_and_says_how_to_ask_for_the_frame(self):
        """Falling back to the whole frame would send MORE than was asked for at the moment something
        is already wrong, and the caller cannot tell a crop from a frame by looking."""
        run, _seen = self._runner(ok=False)
        block, why = adjudicate.picture(self.sm, self.sm["moments"][0], run=run, ffmpeg="ffmpeg")
        self.assertIsNone(block)
        self.assertIn('context="frame"', why)

    def test_the_whole_frame_is_available_when_it_is_asked_for(self):
        block, why = adjudicate.picture(self.sm, self.sm["moments"][0], context="frame")
        self.assertEqual(why, "ok")
        import base64
        self.assertEqual(base64.b64decode(block["data"]), b"WHOLE-FRAME-BYTES")

    def test_no_review_frame_at_all_points_at_unsure(self):
        """A verdict with no picture is a guess, and the protocol has a word for that."""
        m = _nudity()
        m["review_assets"] = {}
        sm = a_map(self.d, [m])
        block, why = adjudicate.picture(sm, sm["moments"][0])
        self.assertIsNone(block)
        self.assertIn("unsure", why)


class RecordTests(unittest.TestCase):
    """Writes. The engine is the only writer and this side refuses what it can refuse first."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.sm = a_map(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_decision_goes_through_the_engine_attributed_to_ai(self):
        """Not written here. The engine holds the lock that serialises read-modify-write on a map, and
        a second writer in another process would lose whichever update landed first — while Adam
        reviews in the app, which is exactly when an adjudicator runs."""
        eng = _Engine()
        ok, why = adjudicate.record("fp1", "m0", "black_box", "a bare breast, centre frame",
                                    maps_dir=self.d, opener=eng)
        self.assertTrue(ok, why)
        body = eng.requests[0]["body"]
        self.assertEqual((body["source"], body["decision"], body["moment"]),
                         ("ai", "black_box", "m0"))
        self.assertIn("bare breast", body["reason"])
        self.assertTrue(eng.requests[0]["url"].startswith("http://127.0.0.1:"))

    def test_a_decision_that_renders_nothing_is_refused_before_it_is_sent(self):
        """One round trip earlier than the engine's own 400, and with the list of what this category
        does accept — the same authority (segmap.decision_fits), a more actionable sentence."""
        eng = _Engine()
        ok, why = adjudicate.record("fp1", "m0", "mute", "sounds bad", maps_dir=self.d, opener=eng)
        self.assertFalse(ok)
        self.assertIn("renders nothing for a nudity moment", why)
        self.assertIn("black_box", why)
        self.assertEqual(eng.requests, [])

    def test_a_decision_without_a_reason_is_refused(self):
        """A verdict nobody human made is only auditable if it says why. This is the one field that
        cannot be defaulted."""
        eng = _Engine()
        ok, why = adjudicate.record("fp1", "m0", "black_box", "  ", maps_dir=self.d, opener=eng)
        self.assertFalse(ok)
        self.assertIn("stated reason", why)
        self.assertEqual(eng.requests, [])

    def test_unsure_is_sent_as_its_own_verdict(self):
        """It is not filtered out here: the engine records it and leaves the decision pending, which is
        what keeps the moment blocking the render."""
        eng = _Engine(payload={"ok": True, "reason": "recorded as unsure"})
        ok, why = adjudicate.record("fp1", "m0", "unsure", "the box is mostly shadow",
                                    maps_dir=self.d, opener=eng)
        self.assertTrue(ok, why)
        self.assertEqual(eng.requests[0]["body"]["decision"], "unsure")

    def test_an_engine_that_is_not_running_is_reported_not_swallowed(self):
        """"Recorded" when nothing was written is the worst possible answer here: the adjudicator
        would move on and the moment would still be pending with nobody expecting it."""
        import urllib.error
        eng = _Engine(fail=urllib.error.URLError("connection refused"))
        ok, why = adjudicate.record("fp1", "m0", "black_box", "clear", maps_dir=self.d, opener=eng)
        self.assertFalse(ok)
        self.assertIn("nothing was recorded", why)

    def test_a_missing_moment_is_named_rather_than_posted(self):
        eng = _Engine()
        ok, why = adjudicate.record("fp1", "m99", "black_box", "clear", maps_dir=self.d, opener=eng)
        self.assertFalse(ok)
        self.assertIn("m99", why)
        self.assertEqual(eng.requests, [])

    def test_the_engine_must_be_on_loopback(self):
        """A remote engine would mean posting decisions about a person's film library across a
        network, and the engine trusts loopback unconditionally because loopback is not a network."""
        with self.assertRaises(ValueError):
            adjudicate.engine_url("http://192.168.1.50:8766")
        self.assertEqual(adjudicate.engine_url("http://127.0.0.1:8766/"), "http://127.0.0.1:8766")


class ToolSurfaceTests(unittest.TestCase):
    """The tools as a client sees them, driven through the real dispatcher."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.state = tempfile.mkdtemp()
        self.sm = a_map(self.d)
        self.eng = _Engine()
        self.tools = adjudicate.build_tools(maps_dir=self.d, state_dir=self.state,
                                            opener=self.eng)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)
        shutil.rmtree(self.state, ignore_errors=True)

    def _call(self, name, args=None):
        import mcp_stdio
        return mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": name, "arguments": args or {}}},
                                self.tools)["result"]

    def test_there_is_no_tool_that_submits_a_film_for_render(self):
        """An adjudicator may answer every card and report that nothing is left. Submit turns a pile
        of judgements into a file a family watches, and that stays a human action."""
        names = [t["name"] for t in self.tools]
        for banned in ("submit", "render", "set_state", "add_moment", "delete_moment"):
            self.assertNotIn(banned, names)
        # Pinned, so a new tool is a deliberate change here. The transcript three (2026-10-06) mute
        # dialogue and undo their own mutes; the VidAngel three (2026-12-26) present timestamps and
        # add/remove AI spans; none of them submits, renders or changes a film's state.
        self.assertEqual(sorted(names), ["add_span", "delete_span", "get_moment_evidence",
                                        "get_transcript", "get_vidangel_timeline", "list_films",
                                        "list_pending_moments", "mark_transcript_read",
                                        "mute_transcript_span", "queue_status", "record_decision",
                                        "unmute_transcript_span"])

    def test_planning_is_possible_without_fetching_a_single_picture(self):
        """A film can carry hundreds of pending moments — one measured episode produced 318 on a
        single label — so the planning call must not carry images."""
        out = self._call("list_pending_moments", {"fingerprint": "fp1"})
        self.assertFalse(out["isError"])
        self.assertTrue(all(b["type"] == "text" for b in out["content"]))
        body = json.loads(out["content"][0]["text"])
        self.assertEqual(body["matched"], 2)
        self.assertEqual(body["moments"][0]["id"], "m0")

    def test_the_page_says_how_much_is_left_after_it(self):
        out = self._call("list_pending_moments", {"fingerprint": "fp1", "limit": 1})
        body = json.loads(out["content"][0]["text"])
        self.assertEqual((body["returned"], body["remaining_after_this_page"]), (1, 1))

    def test_a_batch_is_capped_rather_than_silently_truncated(self):
        """Truncating would answer about eight moments and stay silent about the ninth, and the caller
        would record a verdict for a moment it never saw."""
        out = self._call("get_moment_evidence",
                         {"fingerprint": "fp1", "moment_ids": ["m0"] * (adjudicate.MAX_BATCH + 1)})
        self.assertTrue(out["isError"])
        self.assertIn("at most", out["content"][0]["text"])

    def test_an_unknown_film_is_an_error_a_model_can_read(self):
        out = self._call("queue_status", {"fingerprint": "nope"})
        self.assertTrue(out["isError"])

    def test_the_status_tool_says_the_render_is_blocked_and_by_what(self):
        out = self._call("queue_status", {"fingerprint": "fp1"})
        body = json.loads(out["content"][0]["text"])
        self.assertFalse(body["ready_for_render"])
        self.assertIn("undecided", body["blocking"])
        self.assertEqual(sorted(body["pending_ids"]), ["m0", "m1"])

    def test_a_recorded_decision_reports_the_engine_s_own_sentence(self):
        out = self._call("record_decision", {"fingerprint": "fp1", "moment_id": "m1",
                                             "decision": "mute", "reason": "a flagged word"})
        self.assertFalse(out["isError"])
        self.assertIn("updated", out["content"][0]["text"])

    def test_every_durable_path_is_injectable(self):
        """Visionary polluted its live state dir five separate times. Nothing here may reach
        ~/.expurgate unless a caller asks for it."""
        import inspect
        sig = inspect.signature(adjudicate.build_tools)
        for name in ("maps_dir", "state_dir", "base", "opener", "run", "ffmpeg"):
            self.assertIn(name, sig.parameters)



class TranscriptToolTests(unittest.TestCase):
    """Innuendo: the AI reads the dialogue and mutes word ranges through the engine, as "ai"."""

    DOC = {"transcription": [
        {"tokens": [{"text": " Nice", "offsets": {"from": 0, "to": 300}, "t_dtw": 30, "p": 0.9},
                    {"text": " pair", "offsets": {"from": 350, "to": 600}, "t_dtw": 60, "p": 0.9},
                    {"text": " of", "offsets": {"from": 620, "to": 700}, "t_dtw": 70, "p": 0.9},
                    {"text": " headlights.", "offsets": {"from": 720, "to": 1400}, "t_dtw": 140,
                     "p": 0.9}]},
        {"tokens": [{"text": " Thanks.", "offsets": {"from": 4000, "to": 4500}, "t_dtw": 450,
                     "p": 0.9}]}]}

    def setUp(self):
        import transcript as tr
        self.tr = tr
        self.d = tempfile.mkdtemp()
        self.state = tempfile.mkdtemp()
        a_map(self.d)
        self._scratch = tr.SCRATCH
        tr.SCRATCH = os.path.join(self.d, "scratch")
        wd = os.path.join(tr.SCRATCH, "pass1", "A Film")
        os.makedirs(wd)
        with open(os.path.join(wd, "transcript.json"), "w") as f:
            json.dump(self.DOC, f)
        self.eng = _Engine({"ok": True, "reason": "mute 0..40", "moment": "inn0001"})
        self.tools = adjudicate.build_tools(maps_dir=self.d, state_dir=self.state, opener=self.eng)

    def tearDown(self):
        self.tr.SCRATCH = self._scratch
        shutil.rmtree(self.d, ignore_errors=True)
        shutil.rmtree(self.state, ignore_errors=True)

    def _call(self, name, args):
        import mcp_stdio
        return mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": name, "arguments": args}}, self.tools)["result"]

    def test_the_transcript_reads_in_pages_with_word_ranges(self):
        r = self._call("get_transcript", {"fingerprint": "fp1", "count": 1})
        head = json.loads(r["content"][0]["text"])
        self.assertEqual((head["lines_total"], head["next_start_line"]), (2, 1))
        self.assertIn("[w0-3] Nice pair of headlights.", r["content"][1]["text"])

    def test_a_mute_goes_through_the_engine_as_ai(self):
        r = self._call("mute_transcript_span", {"fingerprint": "fp1", "first_word": 0,
                                                "last_word": 3, "reason": "breasts double meaning"})
        self.assertFalse(r.get("isError"), r)
        body = self.eng.requests[0]["body"]
        self.assertTrue(self.eng.requests[0]["url"].endswith("/api/transcript/mute"))
        self.assertEqual((body["source"], body["first"], body["last"]), ("ai", 0, 3))

    def test_no_reason_means_nothing_is_posted(self):
        r = self._call("mute_transcript_span", {"fingerprint": "fp1", "first_word": 0,
                                                "last_word": 3, "reason": " "})
        self.assertTrue(r.get("isError"))
        self.assertEqual(self.eng.requests, [])

    def test_the_transcript_cannot_be_marked_read_before_every_line_was_served(self):
        adjudicate._SERVED.clear()
        r = self._call("mark_transcript_read", {"fingerprint": "fp1", "summary": "nothing found"})
        self.assertTrue(r.get("isError"))
        self.assertIn("L0", r["content"][0]["text"])
        self.assertEqual(self.eng.requests, [])
        self._call("get_transcript", {"fingerprint": "fp1", "count": 1})
        self.assertTrue(self._call("mark_transcript_read", {"fingerprint": "fp1", "summary": "x"})
                        .get("isError"), "one line of two is not the whole transcript")
        self._call("get_transcript", {"fingerprint": "fp1", "start_line": 1})
        r = self._call("mark_transcript_read", {"fingerprint": "fp1", "summary": "none muted"})
        self.assertFalse(r.get("isError"), r)
        self.assertTrue(self.eng.requests[-1]["url"].endswith("/api/transcript/read"))
        self.assertEqual(self.eng.requests[-1]["body"]["source"], "ai")

    def test_the_briefing_explains_the_transcript_tools(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        text = io.open(os.path.join(here, "docs", "ADJUDICATION.md"), encoding="utf-8").read()
        for name in ("get_transcript", "mute_transcript_span", "unmute_transcript_span",
                     "mark_transcript_read", "innuendo"):
            self.assertIn(name, text)


class VidAngelTimelineToolTests(unittest.TestCase):
    """Task B (2026-12-26): the engine's VidAngel timestamps, read and completed by a local AI.
    get_vidangel_timeline presents the persisted timeline rows with gaps marked; add_span and
    delete_span write the completion back through the engine as "ai", like every other write here."""

    RATE = "24000/1001"

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.state = tempfile.mkdtemp()
        a_map(self.d)
        # Inject a matched record the way attach() would persist one: rows carry local seconds,
        # and the fixture's own moments (nudity ~4.2-12.5s, language ~25.0-25.9s) drive covered.
        sm, _why = segmap.load(segmap.map_path(self.d, "fp1"))
        sm["vidangel"] = {
            "matched": True, "title": "A Film", "year": 2011, "match_score": 0.9,
            "match_reason": "title+year", "scale": 1.0, "offset": 0.0, "n_anchors": 1,
            "confidence": 0.8, "unreliable": [0.0, 100.0], "zones": [[0.0, 100.0]],
            "timeline": [
                {"tag_id": 1, "category": "language", "leaf": "Profanity",
                 "va_start": 25.0, "va_end": 26.0, "local_start": 25.2, "local_end": 25.7},
                {"tag_id": 2, "category": "nudity", "leaf": "Rear",
                 "va_start": 40.0, "va_end": 45.0, "local_start": 40.0, "local_end": 45.0},
                {"tag_id": 3, "category": "unmapped", "leaf": None,
                 "va_start": 60.0, "va_end": 62.0, "local_start": None, "local_end": None}]}
        segmap.save(sm, segmap.map_path(self.d, "fp1"))
        self.eng = _Engine({"ok": True, "reason": "1 moment(s) added", "moment": "man0001"})
        self.tools = adjudicate.build_tools(maps_dir=self.d, state_dir=self.state, opener=self.eng)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)
        shutil.rmtree(self.state, ignore_errors=True)

    def _call(self, name, args):
        import mcp_stdio
        return mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": name, "arguments": args}}, self.tools)["result"]

    def test_the_timeline_arrives_with_gaps_marked(self):
        """covered means a local moment of the same category already sits on the row: the nudity
        row at 40-45s has nothing near it, so it is a gap add_span exists for; the language row
        overlaps the fixture's m1 and is covered; the unmapped row can never be covered."""
        r = self._call("get_vidangel_timeline", {"fingerprint": "fp1"})
        self.assertFalse(r.get("isError"), r)
        body = json.loads(r["content"][0]["text"])
        self.assertEqual(body["film"], "A Film.mkv")
        self.assertEqual(body["match"]["title"], "A Film")
        self.assertEqual([row["covered"] for row in body["rows"]], [True, False, False])
        self.assertIn("add_span", body["note"])

    def test_a_film_without_a_match_says_why(self):
        """Scan-only films carry no vidangel record; the tool must say so instead of presenting
        an empty timeline the model would read as "nothing to do"."""
        sm, _why = segmap.load(segmap.map_path(self.d, "fp1"))
        del sm["vidangel"]
        segmap.save(sm, segmap.map_path(self.d, "fp1"))
        r = self._call("get_vidangel_timeline", {"fingerprint": "fp1"})
        self.assertTrue(r.get("isError"))
        self.assertIn("no VidAngel match", r["content"][0]["text"])

    def test_an_added_span_goes_through_the_engine_as_ai(self):
        """The seconds are the seam's unit, frames are the engine's: the conversion happens here
        with the film's own rate, and the reason rides as the note so it lands on the moment."""
        import timing
        r = self._call("add_span", {"fingerprint": "fp1", "category": "language",
                                    "start_s": 20.0, "end_s": 30.0, "decision": "mute",
                                    "reason": "VidAngel tag 1 has no local moment here"})
        self.assertFalse(r.get("isError"), r)
        self.assertEqual(len(self.eng.requests), 1)
        self.assertTrue(self.eng.requests[0]["url"].endswith("/api/moment"))
        body = self.eng.requests[0]["body"]
        self.assertEqual(body["source"], "ai")
        self.assertEqual(body["category"], "language")
        self.assertEqual(body["decision"], "mute")
        self.assertEqual(body["start_frame"], int(timing.seconds_to_frames(20.0, self.RATE)))
        self.assertEqual(body["end_frame"], int(timing.seconds_to_frames(30.0, self.RATE)))
        self.assertIn("VidAngel tag 1", body["note"])

    def test_an_inverted_span_is_refused_before_anything_is_posted(self):
        r = self._call("add_span", {"fingerprint": "fp1", "start_s": 30.0, "end_s": 20.0,
                                    "reason": "inverted"})
        self.assertTrue(r.get("isError"))
        self.assertEqual(self.eng.requests, [])

    def test_a_decision_that_renders_nothing_is_refused_before_anything_is_posted(self):
        """The same gate record_decision runs: "mute" on a nudity moment would silence nothing."""
        r = self._call("add_span", {"fingerprint": "fp1", "category": "nudity",
                                    "start_s": 5.0, "end_s": 6.0, "decision": "mute",
                                    "reason": "test"})
        self.assertTrue(r.get("isError"))
        self.assertEqual(self.eng.requests, [])

    def test_an_unstated_reason_is_refused(self):
        """A span is a region an AI placed on Adam's film; without a reason there is no audit."""
        r = self._call("add_span", {"fingerprint": "fp1", "start_s": 5.0, "end_s": 6.0,
                                    "reason": " "})
        self.assertTrue(r.get("isError"))
        self.assertEqual(self.eng.requests, [])

    def test_a_delete_is_marked_as_delete_and_carries_the_id(self):
        r = self._call("delete_span", {"fingerprint": "fp1", "moment_id": "man0001"})
        self.assertFalse(r.get("isError"), r)
        body = self.eng.requests[0]["body"]
        self.assertEqual(body["delete"], True)
        self.assertEqual(body["moment"], "man0001")

    def test_a_delete_without_an_id_is_refused(self):
        r = self._call("delete_span", {"fingerprint": "fp1", "moment_id": " "})
        self.assertTrue(r.get("isError"))
        self.assertEqual(self.eng.requests, [])

    def test_the_briefing_explains_the_vidangel_tools(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        text = io.open(os.path.join(here, "docs", "ADJUDICATION.md"), encoding="utf-8").read()
        for name in ("get_vidangel_timeline", "add_span", "delete_span"):
            self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()


class EvidenceRealPixelTests(unittest.TestCase):
    """The whole evidence path on real pixels: a review JPEG in, an MCP image block out.

    test_assets.CropRealPixelTests proves the geometry. This proves the path the adjudicator actually
    takes — representative asset, crop command, temp file, base64, content block — and that what comes
    out the far end is a decodable picture of the detection rather than a plausible picture of
    somewhere else in the frame."""

    W, H = 960, 540
    SRC_W, SRC_H = 3840, 2160
    ACTIVE = (3840, 1606, 0, 277)
    BOX = [0.4, 0.3, 0.1, 0.2]

    @classmethod
    def setUpClass(cls):
        cls.made, cls.why = True, ""
        try:
            from PIL import Image
            import assets
            cls.tmp = tempfile.mkdtemp()
            cls.frame = os.path.join(cls.tmp, "m0_rep.jpg")
            fx, fy, fw, fh = assets.box_in_frame(cls.BOX, cls.SRC_W, cls.SRC_H, cls.ACTIVE)
            im = Image.new("RGB", (cls.W, cls.H), (48, 48, 48))
            for y in range(int(fy * cls.H), int((fy + fh) * cls.H)):
                for x in range(int(fx * cls.W), int((fx + fw) * cls.W)):
                    im.putpixel((x, y), (255, 0, 255))
            im.save(cls.frame, quality=95)
        except Exception as e:
            cls.made, cls.why = False, "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmp", None):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if not self.made:
            self.fail("could not build the evidence fixture: %s" % self.why)
        m = _nudity()
        m["coarse_boxes"] = [list(self.BOX)]
        m["review_assets"] = {"representative": self.frame, "filmstrip": [], "preview": None}
        self.sm = a_map(self.tmp, [m])
        self.sm["media"]["width"], self.sm["media"]["height"] = self.SRC_W, self.SRC_H
        self.sm["media"]["active_area"] = self.ACTIVE

    def _decoded(self, context="crop"):
        import base64
        import versions
        block, why = adjudicate.picture(self.sm, self.sm["moments"][0], context=context,
                                        ffmpeg=versions.FFMPEG)
        self.assertEqual(why, "ok", why)
        self.assertEqual(block["mimeType"], "image/jpeg")
        data = base64.b64decode(block["data"])
        self.assertEqual(data[:2], b"\xff\xd8", "not a JPEG")
        from PIL import Image
        import io as _io
        return Image.open(_io.BytesIO(data)).convert("RGB"), data

    def test_the_image_block_carries_a_real_jpeg_of_the_detection(self):
        """A client that cannot decode the bytes has no evidence at all, and the failure would look
        like a model declining to answer."""
        im, _data = self._decoded()
        hits = sum(1 for y in range(im.size[1]) for x in range(im.size[0])
                   for p in [im.getpixel((x, y))] if p[0] > 150 and p[2] > 150 and p[1] < 120)
        self.assertGreater(hits, 1000)

    def test_the_crop_is_smaller_than_the_frame_it_came_from(self):
        """The exposure half of the argument, asserted rather than claimed."""
        crop, _c = self._decoded("crop")
        whole, _w = self._decoded("frame")
        self.assertEqual(whole.size, (self.W, self.H))
        self.assertLess(crop.size[0] * crop.size[1], whole.size[0] * whole.size[1] * 0.25)

    def test_nothing_is_left_on_disk_afterwards(self):
        """An explicit crop cached beside the frames is a second copy of the material this tool exists
        to keep a person from having to look at."""
        before = set()
        for root, _d, files in os.walk(self.tmp):
            before.update(os.path.join(root, f) for f in files)
        self._decoded()
        after = set()
        for root, _d, files in os.walk(self.tmp):
            after.update(os.path.join(root, f) for f in files)
        self.assertEqual(after, before)

    def test_not_even_an_empty_directory_is_left_in_the_system_temp(self):
        """Live-caught by the test above's sibling: mkdtemp's DIRECTORY survived every crop, so a
        300-moment queue left 300 empty directories nobody would ever notice or clean up."""
        import glob
        before = set(glob.glob(os.path.join(tempfile.gettempdir(), "discretion-crop-*")))
        self._decoded()
        self._decoded()
        after = set(glob.glob(os.path.join(tempfile.gettempdir(), "discretion-crop-*")))
        self.assertEqual(after - before, set())


class EngineUrlTests(unittest.TestCase):
    """The loopback rule is advertised as a guarantee, so it has to actually parse the URL."""

    def test_a_url_with_no_host_is_refused_rather_than_read_as_loopback(self):
        """Live-caught 2026-09-24: "localhost:8766" parses as scheme="localhost" with NO host, and an
        empty host satisfied the check — so a typo passed startup validation and every write failed
        later with a message about the engine not answering, which is the wrong thing to debug."""
        for bad in ("localhost:8766", "http:///api", "127.0.0.1:8766", "nonsense"):
            with self.assertRaises(ValueError, msg=bad):
                adjudicate.engine_url(bad)

    def test_the_refusal_says_what_a_good_one_looks_like(self):
        try:
            adjudicate.engine_url("localhost:8766")
        except ValueError as e:
            self.assertIn("http://127.0.0.1:", str(e))

    def test_loopback_in_every_spelling_is_accepted(self):
        for ok in ("http://127.0.0.1:8766", "http://localhost:8766/", "https://127.0.0.1:9/"):
            self.assertTrue(adjudicate.engine_url(ok).startswith(("http://", "https://")), ok)

    def test_a_routable_host_is_still_refused_for_the_original_reason(self):
        """A remote engine would mean posting decisions about a person's film library across a
        network, and the engine trusts loopback unconditionally because loopback is not a network."""
        with self.assertRaises(ValueError):
            adjudicate.engine_url("http://192.168.1.50:8766")
