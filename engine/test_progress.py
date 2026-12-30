"""The live pipeline record. Each test names what the app would have shown wrong without it."""

import io
import os
import unittest

import progress as pg


class StepTests(unittest.TestCase):
    def test_a_new_pipeline_lists_every_step_pending_in_order(self):
        p = pg.new()
        self.assertEqual([s["key"] for s in p["steps"]], list(pg.KEYS))
        self.assertTrue(all(s["status"] == "pending" for s in p["steps"]))

    def test_starting_a_step_closes_the_one_before_it(self):
        """A stage that never said it finished has, once the next one starts."""
        p = pg.new()
        pg.begin(p, "extract", 100.0)
        pg.begin(p, "structure", 160.0)
        ex = [s for s in p["steps"] if s["key"] == "extract"][0]
        self.assertEqual((ex["status"], ex["seconds"]), ("done", 60.0))
        self.assertEqual(pg.running(p)["key"], "structure")

    def test_progress_gives_a_remaining_time_from_the_rate_so_far(self):
        p = pg.new()
        pg.begin(p, "detect", 0.0)
        pg.tick(p, "detect", 1000, 4000, 100.0)
        s = pg.running(p)
        self.assertEqual((s["done"], s["total"]), (1000, 4000))
        self.assertAlmostEqual(s["eta_seconds"], 300.0)
        self.assertEqual(pg.summary(p), "Detect nudity 25%")

    def test_a_wait_keeps_its_since_while_the_reason_holds_and_progress_clears_it(self):
        p = pg.new()
        pg.wait(p, "someone is streaming from Plex", 10.0)
        pg.wait(p, "someone is streaming from Plex", 130.0)
        self.assertEqual(p["waiting"]["since"], 10.0)
        self.assertEqual(pg.summary(p), "waiting: someone is streaming from Plex")
        pg.begin(p, "download", 200.0)
        self.assertIsNone(p["waiting"])

    def test_a_failure_keeps_the_engines_words_on_the_film(self):
        p = pg.new()
        pg.begin(p, "detect", 0.0)
        pg.fail(p, "detect", "worker exited 1: out of memory", 50.0)
        self.assertEqual(p["error"]["step"], "detect")
        self.assertIn("out of memory", pg.summary(p))

    def test_a_retry_resets_only_its_own_pass(self):
        p = pg.new()
        pg.finish(p, "download", 10.0)
        pg.fail(p, "render", "encode failed", 20.0)
        pg.reset_pass(p, 2)
        self.assertEqual([s for s in p["steps"] if s["key"] == "render"][0]["status"], "pending")
        self.assertEqual([s for s in p["steps"] if s["key"] == "download"][0]["status"], "done")
        self.assertIsNone(p["error"])


    def test_a_new_scan_clears_what_the_last_render_said(self):
        """INCIDENT 2026-12-27: Drive, refused at its quality check and started again, read
        "Scanning. Failed at quality check" with Render ticked done, all through the new scan."""
        p = pg.new()
        pg.finish(p, "decide", 1.0)
        for key in ("download", "fetch", "render"):
            pg.finish(p, key, 10.0)
        pg.fail(p, "qc", "output rejected: mask bleed", 20.0)
        pg.reset_pass(p, 1)
        status = {s["key"]: s["status"] for s in p["steps"]}
        self.assertEqual([status[k] for k in ("download", "fetch", "render", "qc")],
                         ["pending"] * 4)
        self.assertEqual(status["decide"], "done", "what was decided is not part of a run")
        self.assertIsNone(p["error"])
        self.assertNotIn("Failed", pg.summary(p))

    def test_a_scan_that_failed_stays_failed_when_only_the_render_is_reset(self):
        p = pg.new()
        pg.fail(p, "detect", "worker exited 1", 5.0)
        pg.reset_pass(p, 2)
        self.assertEqual(p["error"]["step"], "detect")


class NoteTests(unittest.TestCase):
    def test_a_note_lands_on_the_running_step_and_clears(self):
        p = pg.new()
        pg.begin(p, "download", 0.0, unit="bytes")
        pg.annotate(p, "slowed to 25 MB/s while someone is watching Plex", 1.0)
        self.assertIn("slowed", pg.running(p)["detail"])
        pg.tick(p, "download", 5, 10, 2.0)
        self.assertIn("slowed", pg.running(p)["detail"], "progress must not wipe the note")
        pg.annotate(p, None, 3.0)
        self.assertNotIn("detail", pg.running(p))

    def test_the_note_ends_with_the_step(self):
        """Review 2026-10-06: a download finished while capped kept "slowed ..." on its done row."""
        p = pg.new()
        pg.begin(p, "download", 0.0)
        pg.annotate(p, "slowed to 25 MB/s for a Plex stream", 1.0)
        pg.finish(p, "download", 2.0)
        self.assertNotIn("detail", p["steps"][0])
        pg.begin(p, "fetch", 3.0)
        pg.annotate(p, "slowed", 4.0)
        pg.begin(p, "render", 5.0)                       # auto-close by the next step
        self.assertNotIn("detail", [x for x in p["steps"] if x["key"] == "fetch"][0])

    def test_a_detail_given_at_finish_survives(self):
        p = pg.new()
        pg.begin(p, "detect", 0.0)
        pg.finish(p, "detect", 1.0, detail="1283 moments")
        self.assertEqual([x for x in p["steps"] if x["key"] == "detect"][0]["detail"], "1283 moments")

    def test_no_running_step_no_note(self):
        p = pg.new()
        pg.annotate(p, "x", 1.0)
        self.assertTrue(all("detail" not in s for s in p["steps"]))


class FinishedCountTests(unittest.TestCase):
    """Live-caught 2026-12-28 on Drive's row: "97%  38 of 39 segments  about 20s left" for
    the three and a half minutes after its last segment, while the sound was made and the
    file put together."""

    def _step(self, p):
        return [x for x in p["steps"] if x["key"] == "render"][0]

    def test_a_count_that_is_complete_promises_no_time_left(self):
        p = pg.new()
        pg.tick(p, "render", 0, 39, 0.0, unit="segments")
        pg.tick(p, "render", 38, 39, 600.0)
        self.assertIn("eta_seconds", self._step(p))
        pg.tick(p, "render", 39, 39, 620.0)
        s = self._step(p)
        self.assertEqual((s["done"], s["total"]), (39, 39))
        self.assertNotIn("eta_seconds", s)

    def test_a_note_after_the_count_is_what_the_row_says(self):
        p = pg.new()
        pg.tick(p, "render", 39, 39, 620.0, unit="segments")
        pg.annotate(p, "making the sound", 621.0)
        s = self._step(p)
        self.assertEqual(s["detail"], "making the sound")
        self.assertEqual(s["status"], "running")


class MootStepTests(unittest.TestCase):
    """Looked at 2026-12-28 on both finished films' step lists: two rows of "not needed: ..."
    in the middle of the real work, on every film there will ever be (a film VidAngel does not
    carry is not processed at all, so the nudity detector and the gore checks never run).
    The app hides what is inert (universal, user-dictated): the engine says which rows are."""

    def _view(self):
        p = pg.new()
        pg.finish(p, "download", 1.0)
        pg.skip(p, "detect", 2.0, detail="not needed: the decisions were made before the scan, "
                                         "and a black screen covers the whole picture")
        pg.skip(p, "checks", 3.0, detail="not needed: the filter list already marks these scenes")
        pg.skip(p, "subtitles", 4.0, detail="no English subtitles to read")
        pg.skip(p, "transcribe", 5.0, detail="transcription failed: out of memory")
        return dict((s["key"], s) for s in pg.view(p)["steps"])

    def test_a_step_with_nothing_to_do_is_marked(self):
        v = self._view()
        self.assertIs(v["detect"].get("moot"), True)
        self.assertIs(v["checks"].get("moot"), True)

    def test_a_step_that_could_not_run_is_still_told(self):
        v = self._view()
        self.assertNotIn("moot", v["subtitles"])
        self.assertNotIn("moot", v["transcribe"])
        self.assertNotIn("moot", v["download"])

    def test_the_scans_reasons_open_with_the_words_it_is_known_by(self):
        src = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pass1.py"),
                      encoding="utf-8").read()
        self.assertGreaterEqual(src.count('"' + pg.NOT_NEEDED + ": "), 3)
        self.assertTrue(pg.moot({"status": "skipped", "detail": pg.NOT_NEEDED + ": anything"}))
        self.assertFalse(pg.moot({"status": "done", "detail": pg.NOT_NEEDED + ": anything"}))
        self.assertFalse(pg.moot({"status": "skipped"}))
        self.assertFalse(pg.moot(None))


class ReviewStepTests(unittest.TestCase):
    def _sm(self, state, decided):
        import segmap
        sm = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        sm["state"] = state
        sm["moments"] = [segmap.new_moment("a", "nudity", "X", 0, 10, 0, bucket="review"),
                         segmap.new_moment("b", "nudity", "X", 10, 20, 0, bucket="review")]
        for m in sm["moments"][:decided]:
            m["decision"] = "black_box"
        return sm

    def test_review_progress_comes_from_the_map(self):
        s = pg.review_step(self._sm("awaiting_review", 1), transcript_pending=True)
        self.assertEqual((s["status"], s["done"], s["total"]), ("running", 1, 2))
        self.assertIn("transcript not read", s["detail"])

    def test_a_film_past_review_shows_it_done(self):
        self.assertEqual(pg.review_step(self._sm("pass2_running", 2))["status"], "done")


class ActiveTests(unittest.TestCase):
    def tearDown(self):
        pg.deactivate()

    def test_reports_reach_the_active_film_and_nothing_else(self):
        p, seen = pg.new(), []
        pg.step("download")                       # nothing active: ignored, not an error
        pg.activate("film.mkv", p, on_change=lambda q: seen.append(pg.summary(q)))
        pg.progress("download", 50, 100, unit="bytes")
        pg.done("download")
        pg.waiting("NAS not answering")
        self.assertEqual(seen[0], "Download 50%")
        self.assertEqual([s for s in p["steps"] if s["key"] == "download"][0]["status"], "done")
        self.assertEqual(p["waiting"]["reason"], "NAS not answering")


class MigrateTests(unittest.TestCase):
    def test_a_record_saved_before_a_step_existed_gains_it_in_place(self):
        """Without this the new Subtitles step is invisible for every film already on disk."""
        p = pg.new()
        p["steps"] = [s for s in p["steps"] if s["key"] != "subtitles"]
        p["steps"][0]["status"] = "done"
        pg.migrate(p)
        keys = [s["key"] for s in p["steps"]]
        self.assertEqual(keys, list(pg.KEYS))
        self.assertEqual(p["steps"][0]["status"], "done")
        pg.begin(p, "subtitles", 1.0)
        self.assertEqual(pg.running(p)["key"], "subtitles")

    def test_a_pass_that_already_ran_without_the_step_shows_it_skipped_not_pending(self):
        p = pg.new()
        p["steps"] = [s for s in p["steps"] if s["key"] != "subtitles"]
        for s in p["steps"]:
            if s["key"] in ("download", "extract", "structure", "transcribe", "detect"):
                s["status"] = "done"
        pg.migrate(p)
        sub = [s for s in p["steps"] if s["key"] == "subtitles"][0]
        self.assertEqual(sub["status"], "skipped")

class ReusedTests(unittest.TestCase):
    def test_a_reused_step_says_so_instead_of_a_near_zero_duration(self):
        """Adam, 2026-10-07: "why was the nudity check zero seconds, that seems like a bug"."""
        p = pg.new()
        pg.begin(p, "detect", 100.0)
        pg.mark_reused(p, "detect", 100.7, "reused from an earlier run: 15844 detections over 12057 frames")
        s = [x for x in p["steps"] if x["key"] == "detect"][0]
        self.assertEqual((s["status"], s.get("reused")), ("done", True))
        self.assertNotIn("seconds", s)
        pg.begin(p, "detect", 200.0)
        self.assertNotIn("reused", [x for x in p["steps"] if x["key"] == "detect"][0], "a re-run is not reused")

    def test_the_active_handle_forwards_the_key(self):
        """Live-caught 2026-12-26: pg.reused("extract") raised "missing 1 required positional
        argument: 'key'" — the handle dropped it, and the first resume that hit it killed the scan.
        The test above called the pure mark_reused directly and could not see this."""
        p = pg.new()
        pg.activate("film.mkv", p)
        try:
            pg.reused("extract", "reused from an earlier run")
        finally:
            pg.deactivate()
        s = [x for x in p["steps"] if x["key"] == "extract"][0]
        self.assertEqual((s["status"], s.get("reused")), ("done", True))

class DecideStepTests(unittest.TestCase):
    """The first step in every film's list (user-dictated 2026-12-27: "the deciding happens
    before everything")."""

    def test_it_is_the_first_step_and_an_older_saved_record_gains_it(self):
        self.assertEqual(pg.new()["steps"][0]["key"], "decide")
        old = pg.new()
        old["steps"] = [s for s in old["steps"] if s["key"] != "decide"]
        self.assertEqual(pg.migrate(old)["steps"][0]["key"], "decide")

    def test_what_it_says_follows_the_queue_record(self):
        self.assertEqual(pg.decide_step(None, "checking")["status"], "running")
        waiting = pg.decide_step(None, "needed")
        self.assertEqual(waiting["status"], "running")
        self.assertIn("press Activate", waiting["detail"])
        none = pg.decide_step(None, "none")
        self.assertEqual(none["status"], "skipped")
        self.assertIn("no filters for this title", none["detail"])
        self.assertEqual(pg.decide_step({"groups": {"word:fuck": "keep"}, "tags": {}}),
                         {"status": "done", "detail": "1 choice made"})
        self.assertEqual(pg.decide_step({"groups": {}, "tags": {}})["detail"], "every default kept")
        self.assertEqual(pg.decide_step(None, None)["status"], "pending")
        self.assertEqual(pg.decide_step(None, None, started=True)["status"], "skipped")

    def test_the_view_carries_it(self):
        v = pg.view(None, None, False, plan=None, decide="needed")
        step = [s for s in v["steps"] if s["key"] == "decide"][0]
        self.assertEqual(step["status"], "running")
        v = pg.view(None, None, False, plan={"groups": {}, "tags": {}}, decide="needed")
        self.assertEqual([s for s in v["steps"] if s["key"] == "decide"][0]["status"], "done")

    def test_a_waiting_film_says_so_even_over_an_old_record(self):
        """Live-caught 2026-12-27: Drive, queued again after an old run, carried that run's
        steps — and the Decide step read "stops for review" while the film sat waiting for
        its choices. The step follows the rule that holds the film, not the record."""
        old = pg.new()
        pg.begin(old, "download", 1.0)
        pg.finish(old, "download", 2.0)
        v = pg.view(old, None, False, plan=None, decide="needed")
        step = [s for s in v["steps"] if s["key"] == "decide"][0]
        self.assertEqual(step["status"], "running")
        self.assertIn("press Activate", step["detail"])

    def test_a_film_already_in_review_is_not_called_waiting(self):
        """A film scanned before anything was chosen is held by nothing: its Decide step must
        not claim it waits, though the list is still there to choose from."""
        v = pg.view(None, {"state": "awaiting_review", "moments": []}, False, plan=None, decide="needed")
        step = [s for s in v["steps"] if s["key"] == "decide"][0]
        self.assertEqual(step["status"], "skipped")
        self.assertIn("can still be made", step["detail"])

    def test_a_film_decided_up_front_shows_review_as_not_needed(self):
        sm = {"state": "ready_for_pass_2", "moments": [],
              "plan_result": {"decided": 4, "left": 0}}
        got = pg.review_step(sm)
        self.assertEqual(got["status"], "skipped")
        self.assertIn("decided before the scan", got["detail"])
        # ...but one where the plan left cards for a person, or could not be used, was reviewed.
        for res in ({"decided": 4, "left": 2}, {"unused": "not confirmed"}, None):
            self.assertNotEqual(pg.review_step(dict(sm, plan_result=res))["status"], "skipped")


class WordingTests(unittest.TestCase):
    """Read off Drive's real page, drawn from the engine's own answers (2026-12-28)."""

    def test_a_reused_steps_line_does_not_say_reused_again(self):
        """The app draws the mark "reused" and then the step's line: "Transcribe  reused
        reused from an earlier run: 3774 words"."""
        import re
        here = os.path.dirname(os.path.abspath(__file__))
        seen = 0
        for name in ("pass1.py", "pass2.py", "runners.py"):
            with open(os.path.join(here, name), encoding="utf-8") as f:
                src = f.read()
            for m in re.finditer(r'progress\.reused\(\s*"[a-z_]+",\s*"([^"]*)', src):
                seen += 1
                self.assertFalse(m.group(1).lower().startswith("reused"),
                                 "%s: %r" % (name, m.group(1)))
        self.assertGreaterEqual(seen, 4)

    def test_no_step_is_named_for_a_review_the_app_no_longer_has(self):
        """There has been no per-moment review since 2026-12-27; the step that settles each
        moment by the filters was still titled "Review previews"."""
        titles = dict((k, t) for k, t, _p in pg.STEPS)
        self.assertEqual(titles["previews"], "Apply the filters")


class DetailLengthTests(unittest.TestCase):
    """A step's line is never cut in the middle of a word (live-caught 2026-12-28: Pulp
    Fiction's VidAngel step ended "...; 57 marked word(")."""

    LINE = ("Pulp Fiction (1994): this file is the version the filters were made for (540 of 589 marked words "
            "found, -0.7 s, within 0.3 s). 70 scene(s) placed; 3 stretch(es) muted where only "
            "the sound is marked; 57 marked word(s) not heard, covered as 6-second stretches")

    def test_the_real_line_is_kept_whole(self):
        self.assertGreater(len(self.LINE), 200)
        self.assertEqual(pg.brief(self.LINE), self.LINE)
        p = pg.new()
        pg.begin(p, "vidangel", 1.0)
        pg.finish(p, "vidangel", 2.0, self.LINE)
        self.assertEqual(pg._step(p, "vidangel")["detail"], self.LINE)

    # Pulp Fiction's, 2026-12-28, as the render wrote it.
    VERIFY = ("verified 222274 frames, DV 8.1, mastering display carried through; audio "
              "9270.688s matches the picture within 50 ms; mask QC: 216 probe(s) across 8 "
              "moment(s) confirm the mask covers the approved region and nothing outside it; "
              "edge QC: 92 frame(s) beside 46 black screen(s) are the film's own, and the black "
              "frame next to each is black; mute QC: 405 muted word span(s) and 14 full mute(s) "
              "listened to: silent (loudest -102.1 dB)")

    def test_the_checks_line_is_kept_whole(self):
        """The Quality check row is where the page says the edition passed. At 360 the line
        lost its last gate, the one that listens to the mutes."""
        self.assertGreater(len(self.VERIFY), 360)
        self.assertEqual(pg.brief(self.VERIFY), self.VERIFY)
        p = pg.new()
        pg.begin(p, "qc", 1.0)
        pg.finish(p, "qc", 2.0, self.VERIFY)
        self.assertTrue(pg._step(p, "qc")["detail"].endswith("(loudest -102.1 dB)"))

    def test_a_longer_one_ends_on_a_word(self):
        long_ = " ".join(["word%d" % i for i in range(200)])
        got = pg.brief(long_)
        self.assertLessEqual(len(got), pg.DETAIL_MAX)
        self.assertTrue(got.endswith("\u2026"))
        self.assertTrue(long_.startswith(got[:-1].rstrip()))
        self.assertIn(got[:-1].rstrip().split(" ")[-1], long_.split(" "))
        # one unbroken run has no word to end on
        self.assertEqual(len(pg.brief("x" * 1000)), pg.DETAIL_MAX)

    def test_every_way_a_line_is_set(self):
        long_ = " ".join(["word%d" % i for i in range(200)])
        p = pg.new()
        pg.begin(p, "download", 1.0)
        pg.annotate(p, long_, 1.5)
        self.assertTrue(pg._step(p, "download")["detail"].endswith("\u2026"))
        pg.skip(p, "detect", 2.0, long_)
        self.assertTrue(pg._step(p, "detect")["detail"].endswith("\u2026"))
        pg.wait(p, long_, 3.0)
        self.assertTrue(p["waiting"]["reason"].endswith("\u2026"))


if __name__ == "__main__":
    unittest.main()


class TransferReportTests(unittest.TestCase):
    """2026-10-07: the download step says how fast and over which link, like Visionary's panel."""

    def _report(self, link=None):
        t = [0.0]
        r = pg.TransferReport(key="download", link=link, clock=lambda: t[0])
        notes, ticks = [], []
        real = (pg.note, pg.progress)
        pg.note = notes.append
        pg.progress = lambda key, done, total, unit=None: ticks.append((key, done))
        self.addCleanup(lambda: setattr(pg, "note", real[0]))
        self.addCleanup(lambda: setattr(pg, "progress", real[1]))
        return r, t, notes, ticks

    def test_resumed_bytes_never_count_as_speed(self):
        r, t, notes, ticks = self._report()
        r.bytes(30 * 10 ** 9, 47 * 10 ** 9)          # resumed: 30 GB already on disk
        t[0] = 4.0
        r.bytes(30 * 10 ** 9 + 600 * 10 ** 6, 47 * 10 ** 9)
        self.assertEqual(round(r.rate / 1e6), 150)
        self.assertEqual(notes[-1], "150 MB/s")

    def test_the_link_and_a_cap_join_the_line(self):
        ln = {"kind": "Ethernet", "name": "Living Room 5G LAN", "speed": "2.5 GbE"}
        r, t, notes, ticks = self._report(link=lambda: ln)
        r.throttled(True, "someone is streaming from Plex")
        self.assertEqual(notes[-1], "Ethernet · Living Room 5G LAN · 2.5 GbE · "
                                    "slowed to 25 MB/s for a Plex stream")
