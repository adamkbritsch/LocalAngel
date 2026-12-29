"""Tests for the engine's HTTP surface. Pure logic only — no sockets."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cancel  # noqa: E402
import segmap  # noqa: E402
import server
import worklist  # noqa: E402


class _Maps(unittest.TestCase):
    """Every durable file must be redirected in tests. Visionary polluted its live state dir five
    separate times, and a test that writes into ~/.expurgate would corrupt a real review."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self._real = server.MAPS_DIR
        self._real_state = server.STATE_DIR
        self._real_token = server.TOKEN_PATH
        # TOKEN_PATH too (2026-12-26): build_state now publishes the remote token, and reading the
        # real ~/.expurgate/remote_token here would put a live credential into every state assertion.
        server.TOKEN_PATH = os.path.join(self.d, "remote_token")
        server.MAPS_DIR = self.d
        # STATE_DIR TOO, and it was missing. build_state reads the work list from
        # worklist.list_path(STATE_DIR) as well as the maps from MAPS_DIR, so patching only the
        # second left every queue assertion reading the developer's REAL ~/.expurgate/queue.json.
        # It passed for as long as that file happened not to exist, then three tests broke the
        # moment a film was queued in the live app — a failure with nothing to do with the code
        # under test. This class's own docstring is the warning it did not take.
        server.STATE_DIR = self.d
        self.sm = segmap.new_map("fp1", "A Film.mkv", 100.0, "24000/1001", 3840, 2160)
        self.sm["moments"] = [
            segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0,
                              severity=4, bucket="review"),
            segmap.new_moment("m1", "language", "deity", 200, 210, 1,
                              severity=2, bucket="review"),
            segmap.new_moment("m2", "language", "deity", 300, 310, 1,
                              severity=2, bucket="review"),
            segmap.new_moment("m3", "nudity", "FEET_EXPOSED", 400, 500, 2,
                              severity=1, bucket="low_confidence"),
        ]
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))

    def tearDown(self):
        server.MAPS_DIR = self._real
        server.STATE_DIR = self._real_state
        server.TOKEN_PATH = self._real_token
        server._SELECTED["fingerprint"] = None
        # The undo stacks are module state keyed by fingerprint, and every test here uses "fp1".
        # Leaving them behind let one test's apply be undone by the next test's "nothing to undo"
        # case, which passed for the wrong reason until it did not.
        server._UNDO.clear()
        shutil.rmtree(self.d, ignore_errors=True)


class TestPollCost(_Maps):
    """The state is asked for forty times a minute by every front that is open. MEASURED
    2026-12-28 on the Ally, the backend, with two films: 0.2 s of the engine's processor a
    request (11 MB of maps parsed from disk, twice) and 600 KB sent, 99% of it for review
    screens the app has not had since 2026-12-27."""

    def _counting(self):
        calls, real = [], segmap.load

        def load(path, *a, **k):
            calls.append(os.path.basename(path))
            return real(path, *a, **k)
        return calls, mock.patch.object(server.segmap, "load", load)

    def test_a_map_is_read_from_disk_once_until_its_file_changes(self):
        calls, patched = self._counting()
        with patched:
            server.build_state()
            server._worklist_view()
            server.state_answer("/api/state")
            self.assertEqual(calls, ["fp1.json"])
            self.sm["state_detail"] = "changed on disk"
            segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
            self.assertEqual(server.build_state()["queue"][0]["state_detail"], "changed on disk")
            self.assertEqual(calls, ["fp1.json", "fp1.json"])
            server.build_state()
            self.assertEqual(len(calls), 2)
            os.remove(segmap.map_path(self.d, "fp1"))
            self.assertEqual(server.build_state()["queue"], [])

    def test_a_second_film_costs_one_read_and_the_first_none(self):
        calls, patched = self._counting()
        with patched:
            server.build_state()
            other = segmap.new_map("fp2", "B Film.mkv", 100.0, "24000/1001", 3840, 2160)
            segmap.save(other, segmap.map_path(self.d, "fp2"))
            names = [r["fingerprint"] for r in server.build_state()["queue"]]
            self.assertEqual(sorted(names), ["fp1", "fp2"])
            self.assertEqual(calls, ["fp1.json", "fp2.json"])

    REVIEW_ERA = ("moments", "coverage", "labels_present", "calibration", "adjudication",
                  "undo_depth", "vidangel", "proxy")

    def test_the_routine_answer_carries_nothing_for_the_review_screens(self):
        st = server.state_answer("/api/state")
        for key in self.REVIEW_ERA:
            self.assertNotIn(key, st)
        # everything the app's StateDTO reads, and what the deploy script and Visionary ask
        for key in ("status", "status_line", "settings", "plex", "visionary", "renames",
                    "automation", "queue", "max_queue", "selected", "worklist",
                    "events"):
            self.assertIn(key, st)
        self.assertEqual(st["queue"][0]["fingerprint"], "fp1")
        self.assertLess(len(json.dumps(st)), 6000)

    def test_the_whole_of_it_is_still_there_for_whoever_asks(self):
        st = server.state_answer("/api/state?full=1")
        for key in self.REVIEW_ERA:
            self.assertIn(key, st)
        self.assertEqual(len(st["moments"]), 4)
        self.assertIn("worklist", st)
        # and for the code that builds it directly
        self.assertEqual(len(server.build_state()["moments"]), 4)


class TestState(_Maps):
    def test_lists_the_queue_with_bucket_counts(self):
        st = server.build_state()
        self.assertEqual(len(st["queue"]), 1)
        self.assertEqual(st["queue"][0]["counts"]["review"]["total"], 3)

    def test_selects_the_first_film_when_none_chosen(self):
        st = server.build_state()
        self.assertEqual(st["selected"], "fp1")
        self.assertEqual(len(st["moments"]), 4)

    def test_the_state_carries_the_selected_films_vidangel_record(self):
        # V4 (docs/VIDANGEL.md): absent when the film was never joined to VidAngel — the review
        # UI must be able to tell "not joined" from "joined, confidence 0".
        self.assertIsNone(server.build_state()["vidangel"])
        self.sm["vidangel"] = {"matched": True, "confidence": 0.4, "zones": [[10.0, 20.0]]}
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
        self.assertEqual(server.build_state()["vidangel"]["confidence"], 0.4)

    def test_max_queue_comes_from_the_pins(self):
        self.assertEqual(server.build_state()["max_queue"], 5)

    def test_an_unreadable_map_is_skipped_not_fatal(self):
        """One corrupt file must not take the whole queue down."""
        with open(os.path.join(self.d, "bad.json"), "w") as f:
            f.write("{truncated")
        self.assertEqual(len(server.build_state()["queue"]), 1)


class LivePipelineTests(_Maps):
    """2026-10-06, "I want to see what's happening"."""

    def tearDown(self):
        server._SUP["supervisor"] = None
        super(LivePipelineTests, self).tearDown()

    def test_every_row_carries_its_timeline(self):
        st = server.build_state()
        pipe = st["queue"][0]["pipeline"]
        self.assertEqual([x["key"] for x in pipe["steps"]][:2], ["decide", "download"])
        self.assertIn("status_line", st)

    def test_a_saved_record_is_shown_when_nothing_is_armed(self):
        import progress
        wl = worklist.new_list()
        worklist.add(wl, "/Media/A Film.mkv", "PG")
        wl["items"][-1]["fingerprint"] = "fp1"
        worklist.save(wl, worklist.list_path(self.d))
        p = progress.new()
        progress.fail(p, "detect", "worker exited 1", 10.0)
        with open(os.path.join(self.d, "pipelines.json"), "w") as f:
            json.dump({"/Media/A Film.mkv": p}, f)
        row = server.build_state()["queue"][0]
        self.assertIn("worker exited 1", row["pipeline"]["summary"])

    def test_enabled_drops_the_moment_deactivate_is_asked(self):
        """Visionary keys its yield on `enabled`; `running` stays true until the pass ends."""
        class _Sup(object):
            current, last_error, lease_state = ("pass1", "/Media/A Film.mkv"), None, None
            stopped_because = None
            ai_paused = False

            def running(self):
                return True

            def armed(self):
                return False

            def pipeline_for(self, path):
                return None

            def parked(self):
                return {}

        server._SUP["supervisor"] = _Sup()
        st = server.build_state()
        self.assertEqual((st["automation"]["running"], st["automation"]["enabled"]), (True, False))
        self.assertIn("Deactivated", st["status_line"])


class FailedBeforeAMapTests(_Maps):
    def test_it_shows_failed_and_is_not_counted_as_waiting(self):
        """2026-10-06, Drive: the header said "Starting the next film." over a film that had failed."""
        wl = worklist.new_list()
        worklist.add(wl, "/Media/Drive.mkv", "PG")
        wl["items"][-1]["failed"] = "extract failed: Trailing garbage after a filter"
        worklist.save(wl, worklist.list_path(self.d))
        st = server.build_state()
        row = [r for r in st["queue"] if r.get("remote_path") == "/Media/Drive.mkv"][0]
        self.assertEqual(row["state"], "failed")
        self.assertIn("Trailing garbage", row["note"])
        self.assertEqual(st["automation"]["waiting"], 0)

    def test_an_idle_runner_with_a_failure_says_so(self):
        line = server.status_line({"running": True, "enabled": True, "waiting": 0},
                                  [{"remote_path": "/M/a.mkv", "state": "failed"}])
        self.assertIn("1 film failed", line)


class SettingsEndpointTests(_Maps):
    def test_the_state_carries_validated_settings_and_the_last_stream_check(self):
        with open(os.path.join(self.d, "settings.json"), "w") as f:
            json.dump({"plex_throttle": "off"}, f)
        st = server.build_state()
        self.assertIs(st["settings"]["plex_throttle"], False)
        self.assertIs(st["settings"]["yield_to_visionary"], True)
        self.assertIn("busy", st["plex"])

    def test_the_tries_are_served_as_a_number_and_saved_through_the_same_door(self):
        """The app decodes it as Int (2026-12-27)."""
        self.assertEqual(server.build_state()["settings"]["download_attempts"], 3)
        code, payload = server.apply_settings({"download_attempts": 7}, None)
        self.assertEqual((code, payload["settings"]["download_attempts"]), (200, 7))
        code, payload = server.apply_settings({"download_attempts": "nine"}, None)
        self.assertEqual((code, payload["settings"]["download_attempts"]), (200, 3))
        self.assertEqual(server.build_state()["settings"]["download_attempts"], 3)

    def test_the_ai_summaries_switch_is_served_as_a_bool_and_saved_through_the_same_door(self):
        """Decided 2026-12-27: the AI summaries have a switch in the settings. The app decodes it as
        Bool; on until switched off."""
        self.assertIs(server.build_state()["settings"]["ai_summaries"], True)
        code, payload = server.apply_settings({"ai_summaries": False}, None)
        self.assertEqual((code, payload["settings"]["ai_summaries"]), (200, False))
        self.assertIs(server.build_state()["settings"]["ai_summaries"], False)
        code, payload = server.apply_settings({"ai_summaries": "sometimes"}, None)
        self.assertEqual((code, payload["settings"]["ai_summaries"]), (200, True))

    def test_the_sound_fill_switch_is_served_as_a_bool_and_saved_through_the_same_door(self):
        self.assertIs(server.build_state()["settings"]["sound_fill"], True)
        code, payload = server.apply_settings({"sound_fill": False}, None)
        self.assertEqual((code, payload["settings"]["sound_fill"]), (200, False))
        self.assertIs(server.build_state()["settings"]["sound_fill"], False)
        self.assertIs(server.build_state()["settings"]["ai_summaries"], True)
        code, payload = server.apply_settings({"sound_fill": "sometimes"}, None)
        self.assertEqual((code, payload["settings"]["sound_fill"]), (200, True))

    def test_the_runner_is_handed_the_disk_and_the_films_size_to_ask(self):
        """Room for a film is checked on the disk THIS engine works on (diskroom.py)."""
        import inspect
        src = inspect.getsource(server.supervisor)
        self.assertIn("disk_free=diskroom.free_gb", src)
        self.assertIn("remote_size=transfer.size", src)

    def test_a_write_lands_under_the_redirected_state_dir(self):
        code, payload = server.apply_settings({"plex_throttle": False, "junk": 1}, None)
        self.assertEqual((code, payload["settings"]["plex_throttle"]), (200, False))
        self.assertTrue(os.path.exists(os.path.join(self.d, "settings.json")))
        self.assertNotIn("junk", payload["settings"])

    def test_a_body_that_is_not_an_object_is_refused(self):
        self.assertEqual(server.apply_settings([1, 2], None)[0], 400)

    def test_pause_visionary_acts_on_the_pass_in_flight(self):
        calls = []

        class _Sup(object):
            def release_now(self, why):
                calls.append(("release", why))

            def lease_now(self):
                calls.append(("take", None))

        server.apply_settings({"yield_to_visionary": False}, _Sup())
        server.apply_settings({"yield_to_visionary": False}, _Sup())     # unchanged: nothing
        server.apply_settings({"yield_to_visionary": True}, _Sup())
        self.assertEqual([c[0] for c in calls], ["release", "take"])

    def test_the_setup_view_summarises_preflight(self):
        import preflight
        real = preflight.run_all
        preflight.run_all = lambda: [
            {"id": "tool:ffmpeg", "ok": True, "severity": "fail", "detail": "/x", "fix": ""},
            {"id": "disk:scratch", "ok": False, "severity": "fail", "detail": "10 GB free", "fix": "free space"},
            {"id": "lexicon:deity", "ok": False, "severity": "warn", "detail": "0 entries", "fix": "add"}]
        try:
            v = server.preflight_view()
        finally:
            preflight.run_all = real
        self.assertEqual((v["hard_ok"], v["failed"], v["warned"]), (False, 1, 1))


class StoppedCountsTests(_Maps):
    def test_what_is_left_is_counted_now_not_when_it_stopped(self):
        """Review 2026-10-07: a removed film was still counted by a snapshot taken at the stop."""
        class _Sup(object):
            current, last_error, lease_state = None, None, None
            stopped_because = {"auto": True, "why": "finished", "at": 1.0}
            ai_paused = False

            def running(self):
                return False

            def armed(self):
                return False

            def pipeline_for(self, path):
                return None

            def parked(self):
                return {}

        server._SUP["supervisor"] = _Sup()
        try:
            wl = worklist.new_list()
            worklist.add(wl, "/Media/A Film.mkv", "PG")
            wl["items"][-1]["fingerprint"] = "fp1"
            worklist.save(wl, worklist.list_path(self.d))
            self.sm["state"] = "awaiting_review"
            segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
            st = server.build_state()
            self.assertEqual(st["automation"]["stopped"]["left"]["review"], 1)
            worklist.save(worklist.new_list(), worklist.list_path(self.d))
            st = server.build_state()
            self.assertEqual(st["automation"]["stopped"]["left"]["review"], 0)
        finally:
            server._SUP["supervisor"] = None


class ArmPipelineTests(unittest.TestCase):
    """Send to render and Retry arm the pipeline: it switches itself off when drained (2026-10-07),
    and a Send to render that then did nothing would be a decorative button."""

    class _Sup(object):
        def __init__(self, armed):
            self._armed, self.starts = armed, 0

        def armed(self):
            return self._armed

        def start(self):
            self.starts += 1
            self._armed = True
            return True

    def test_an_off_pipeline_is_started(self):
        sup = self._Sup(False)
        self.assertTrue(server.arm_pipeline("film sent to render", get=lambda: sup))
        self.assertEqual(sup.starts, 1)

    def test_start_is_always_asked_never_an_unlocked_armed_read(self):
        """Review 2026-10-07: an "already armed" shortcut could answer yes a moment before the
        runner switched itself off over the film just sent. start() is ordered against that."""
        sup = self._Sup(True)
        self.assertTrue(server.arm_pipeline("film sent to render", get=lambda: sup))
        self.assertEqual(sup.starts, 1)


class StatusLineTests(unittest.TestCase):
    """The sentence under the app's name. Every count in it comes off the films on the screen."""

    OFF = {"running": False}
    IDLE = {"running": True, "enabled": True}

    @staticmethod
    def row(**kw):
        return dict({"remote_path": "/M/%d.mkv" % id(kw), "state": "unscanned", "plan": None}, **kw)

    def test_finished_films_are_said_to_be_finished(self):
        """Seen 2026-12-28 with two films done: "Off." and, with the pipeline on, "Idle. Nothing
        queued." over a queue of two."""
        done = [self.row(state="done", plan={}), self.row(state="done", plan={})]
        self.assertEqual(server.status_line(self.OFF, done), "Off. Every film is finished.")
        self.assertEqual(server.status_line(self.IDLE, done), "Idle. Every film is finished.")
        self.assertEqual(server.status_line(
            {"running": False, "stopped": {"auto": True, "left": {}}}, done), "Off. Every film is finished.")

    def test_an_empty_queue(self):
        self.assertEqual(server.status_line(self.OFF, []), "Off. No films yet.")
        self.assertEqual(server.status_line(self.IDLE, []), "Idle. No films yet.")

    def test_a_film_nobody_started_waits_for_start(self):
        rows = [self.row(decide="needed", needs_decision=True), self.row(state="done", plan={})]
        self.assertEqual(server.status_line(self.OFF, rows), "Off. 1 film is waiting for you to press Start.")

    def test_a_film_still_being_looked_up_does_not_wait_for_a_person(self):
        """It has no Start button yet; the header used to send you to press it."""
        rows = [self.row(decide="checking", needs_decision=True)]
        self.assertEqual(server.status_line(self.OFF, rows), "Off. 1 film is being looked up on VidAngel.")

    def test_each_reason_is_counted_once(self):
        rows = [self.row(state="failed", plan={}), self.row(unavailable=True, decide="none"),
                self.row(decide="needed", needs_decision=True), self.row(decide="needed", needs_decision=True),
                self.row(plan={}, pipeline={"error": {"step": "download", "message": "no room"}})]
        self.assertEqual(server.status_line(self.OFF, rows),
                         "Off. 2 films are waiting for you to press Start, 2 films failed, "
                         "VidAngel has no filters for 1 film.")

    def test_the_words_of_the_review_that_is_gone_are_never_said(self):
        for state in ("awaiting_review", "awaiting_mask_qc"):
            line = server.status_line(self.IDLE, [self.row(state=state)])
            self.assertEqual(line, "Idle. 1 film is waiting for you to press Start.")

    def test_an_old_error_does_not_lead_over_the_film_it_is_on(self):
        auto = {"running": False, "last_error": "OSError: x265 exited 1", "stopped": {"auto": True, "left": {"failed": 1}}}
        failed = [self.row(state="failed", plan={})]
        self.assertEqual(server.status_line(auto, failed), "Off. 1 film failed.")
        self.assertEqual(server.status_line(dict(auto, stopped=None), failed), "Off. 1 film failed.")
        self.assertEqual(server.status_line({"running": False, "last_error": "the disk is gone"}, []),
                         "Off: the disk is gone")

    def test_off_with_work_says_what_to_do(self):
        """Also a film stopped after its scan: `waiting` counted only unscanned ones, so a film
        stopped in the middle of its render left the header at "Off."."""
        for state in ("unscanned", "ready_for_pass_2"):
            line = server.status_line(self.OFF, [self.row(state=state, plan={})])
            self.assertEqual(line, "Off. 1 film is in line; Activate carries on with it.")

    def test_working_names_the_film_and_the_step(self):
        rows = [{"remote_path": "/M/a.mkv", "title": "a.mkv",
                 "pipeline": {"summary": "waiting: someone is streaming from Plex"}}]
        for kind, said in (("pass1", "Preparing a."), ("pass2", "Making the edition of a.")):
            line = server.status_line({"running": True, "enabled": True, "current": [kind, "/M/a.mkv"]}, rows)
            self.assertEqual(line, said + " Waiting: someone is streaming from Plex")


class ShortNameTests(unittest.TestCase):
    def test_release_tags_and_extension_go(self):
        self.assertEqual(server.short_name(
            "Drive (2011) {edition-Theatrical} [2160p UHD BluRay HEVC 10bit TrueHD 7.1 Atmos].mkv"),
            "Drive (2011) {edition-Theatrical}")
        self.assertEqual(server.short_name("a.mkv"), "a")


class EventTextTests(unittest.TestCase):
    """The app's Runner log and Settings' Recent issues print these."""

    FILM = "/MediaVolume3/Movies/Drive (2011)/Drive (2011) [2160p].mkv"

    def test_a_log_line_is_a_sentence_about_the_film(self):
        for kind, detail, said in (
                ("pass1_start", {}, "Started preparing Drive (2011)."),
                ("pass1_done", {"counts": {"review": {"total": 76}}}, "Drive (2011) is prepared."),
                ("pass2_start", {}, "Started making the edition of Drive (2011)."),
                ("pass2_done", {"output": "/M/Drive (2011) {edition-Filtered G}.mkv"},
                 "Made Drive (2011) {edition-Filtered G}.mkv."),
                ("pass2_failed", {"error": "mask QC failed"}, "Making the edition of Drive (2011) failed: mask QC failed."),
                ("pass1_failed", {"error": None}, "Preparing Drive (2011) failed."),
                ("paused", {}, "Stopped Drive (2011). Activate carries on from there."),
                ("download_parked", {"why": "no room."}, "Drive (2011) is set aside: no room.")):
            self.assertEqual(server.event_text(kind, dict(detail, path=self.FILM)), said)
        self.assertEqual(server.event_text("activated", {"why": "Start was pressed"}), "Activated: Start was pressed.")

    def test_a_kind_nobody_worded_is_still_printed(self):
        self.assertEqual(server.event_text("odd_thing", {"path": self.FILM, "n": 2}),
                         "odd thing: n 2, path Drive (2011) [2160p].mkv")


class CancelInFlightTests(_Maps):
    """Removal has to stop the work, not just hide the row (user-dictated 2026-09-24)."""

    def tearDown(self):
        for key, _set in cancel.active():
            cancel.release(key)
        _Maps.tearDown(self)

    def test_the_pass_on_that_path_is_cancelled(self):
        ev = cancel.token("/Media/Movies/a.mkv")
        ok, why = server.cancel_in_flight("/Media/Movies/a.mkv")
        self.assertTrue(ok, why)
        self.assertTrue(ev.is_set())

    def test_a_film_with_no_pass_running_reports_so_and_registers_nothing(self):
        ok, why = server.cancel_in_flight("/Media/Movies/idle.mkv")
        self.assertFalse(ok)
        self.assertIn("nothing in flight", why)
        self.assertEqual(cancel.active(), [])

    def test_a_map_derived_row_is_matched_by_file_name(self):
        """A row built from a segment map has no remote path at all — the file name is the only
        thing the engine can match against the path the supervisor says it is working on."""
        running = "/MediaVolume2/TV-Shows/Mad Men/s01e01.mkv"
        ev = cancel.token(running)

        class _Sup(object):
            current = ("pass1", running)

        ok, why = server.cancel_in_flight(None, "s01e01.mkv", _Sup())
        self.assertTrue(ok, why)
        self.assertTrue(ev.is_set())

    def test_a_name_that_does_not_match_what_is_running_cancels_nothing(self):
        ev = cancel.token("/Media/other.mkv")

        class _Sup(object):
            current = ("pass1", "/Media/other.mkv")

        ok, _why = server.cancel_in_flight(None, "notit.mkv", _Sup())
        self.assertFalse(ok)
        self.assertFalse(ev.is_set(), "a near miss must never cancel the wrong film")

    def test_an_idle_supervisor_is_handled(self):
        class _Sup(object):
            current = None

        self.assertEqual(server.cancel_in_flight(None, "a.mkv", _Sup())[0], False)
        self.assertEqual(server.cancel_in_flight(None, "a.mkv", None)[0], False)


class RemoveFilmTests(_Maps):
    """Removal has to act on the row the queue is SHOWING, not on a list it may not be in."""

    def test_a_map_with_no_worklist_entry_can_still_be_removed(self):
        """The case that made the x look broken. build_state lists orphan maps deliberately, so on a
        machine with no queue.json every row was one, and worklist.remove searched a list none of
        them were in and reported "not queued"."""
        wl = {"items": []}
        ok, why, touched = server.remove_film(wl, "fp1", None)
        self.assertTrue(ok, why)
        self.assertFalse(touched, "there was no worklist entry to touch")
        self.assertFalse(os.path.exists(segmap.map_path(self.d, "fp1")))

    def test_the_map_is_archived_not_deleted(self):
        """The confirmation promises the scan and decisions stay on disk. They have to."""
        before = json.load(open(segmap.map_path(self.d, "fp1")))
        server.remove_film({"items": []}, "fp1", None)
        moved = os.path.join(self.d, server.ARCHIVE_DIRNAME, "fp1.json")
        self.assertTrue(os.path.exists(moved), "the map must survive somewhere")
        self.assertEqual(json.load(open(moved)), before, "byte-for-byte, not a rewrite")

    def test_an_archived_map_leaves_the_listing(self):
        self.assertIn("fp1", [f.get("fingerprint") for f in server.build_state()["queue"]])
        server.remove_film({"items": []}, "fp1", None)
        self.assertNotIn("fp1", [f.get("fingerprint") for f in server.build_state()["queue"]])

    def test_a_worklist_entry_goes_by_fingerprint(self):
        """The app has the fingerprint for any scanned film; remote_path is null on a map row."""
        wl = {"items": [{"remote_path": "/Media/a.mkv", "fingerprint": "fp1", "tier": "PG"}]}
        ok, _why, touched = server.remove_film(wl, "fp1", None)
        self.assertTrue(ok)
        self.assertTrue(touched)
        self.assertEqual(wl["items"], [])

    def test_an_unscanned_entry_falls_back_to_the_remote_path(self):
        """A film queued but never scanned has no fingerprint at all — only a path."""
        wl = {"items": [{"remote_path": "/Media/b.mkv", "tier": "PG"}]}
        ok, _why, touched = server.remove_film(wl, None, "/Media/b.mkv")
        self.assertTrue(ok)
        self.assertTrue(touched)
        self.assertEqual(wl["items"], [])

    def test_removing_something_that_is_neither_is_refused(self):
        ok, why, _t = server.remove_film({"items": []}, "nope", "/Media/nope.mkv")
        self.assertFalse(ok)
        self.assertIn("not queued", why)


class TestDecision(_Maps):
    def test_single_moment(self):
        ok, why, n = server.apply_decision("fp1", "blackout", moment_id="m0")
        self.assertTrue(ok)
        self.assertEqual(n, 1)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][0]["decision"], "blackout")
        self.assertEqual(sm["moments"][0]["decision_source"], "me")

    def test_bulk_by_label_hits_every_match(self):
        """The action that makes a long queue tractable — one keypress for every instance of a
        word in the film."""
        ok, _why, n = server.apply_decision("fp1", "mute", label="deity", scope="label")
        self.assertTrue(ok)
        self.assertEqual(n, 2)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][1]["decision_source"], "bulk_rule")

    def test_bulk_does_not_touch_other_labels(self):
        server.apply_decision("fp1", "mute", label="deity", scope="label")
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][0]["decision"], "pending")

    def test_pending_clears_a_decision(self):
        """The review screen's U key. It had never worked: `pending` fits no category, so the
        inert-decision gate refused it every time and a misplaced keystroke on one moment could
        only be undone by the bulk undo, which does not cover single decisions."""
        server.apply_decision("fp1", "blackout", moment_id="m0")
        ok, why, n = server.apply_decision("fp1", "pending", moment_id="m0")
        self.assertTrue(ok, why)
        self.assertEqual(n, 1)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["moments"][0]["decision"], "pending")
        self.assertIsNone(sm["moments"][0]["decision_source"])

    def test_clearing_an_undecided_moment_says_so_instead_of_writing(self):
        ok, why, n = server.apply_decision("fp1", "pending", moment_id="m0")
        self.assertFalse(ok)
        self.assertEqual(n, 0)
        self.assertIn("already undecided", why)

    def test_pending_by_label_clears_every_match(self):
        server.apply_decision("fp1", "mute", label="deity", scope="label")
        ok, _why, n = server.apply_decision("fp1", "pending", label="deity", scope="label")
        self.assertTrue(ok)
        self.assertEqual(n, 2)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertTrue(all(m["decision"] == "pending" for m in sm["moments"] if m.get("label") == "deity"))

    def test_an_unknown_decision_is_refused(self):
        """A typo'd action must not be written into the map as if it were real."""
        ok, why, _n = server.apply_decision("fp1", "obliterate", moment_id="m0")
        self.assertFalse(ok)
        self.assertIn("unknown decision", why)

    def test_an_unknown_film_is_refused(self):
        self.assertFalse(server.apply_decision("nope", "mute", moment_id="m0")[0])

    def test_a_miss_reports_zero_rather_than_success(self):
        ok, _why, n = server.apply_decision("fp1", "mute", moment_id="nosuch")
        self.assertFalse(ok)
        self.assertEqual(n, 0)


class TestSubmitGate(_Maps):
    def test_refused_while_gating_moments_are_undecided(self):
        ready, reason = segmap.ready_for_pass2(self.sm)
        self.assertFalse(ready)
        self.assertIn("undecided", reason)

    def test_low_confidence_does_not_block(self):
        """m3 is low_confidence and stays pending; the other three decide the gate."""
        for mid, dec in (("m0", "blackout"), ("m1", "mute"), ("m2", "mute")):
            server.apply_decision("fp1", dec, moment_id=mid)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertTrue(segmap.ready_for_pass2(sm)[0])



class QueueEndpointTests(unittest.TestCase):
    """The queue card's surface. All of it is local-file work, because /api/state is polled every
    1.5 s and a cold NAS cache on that path would hang every poll for the length of an outage."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.olds = server.STATE_DIR, server.MAPS_DIR
        server.STATE_DIR = self.tmp
        server.MAPS_DIR = os.path.join(self.tmp, "maps")
        os.makedirs(server.MAPS_DIR, exist_ok=True)
        server._SUP["supervisor"] = None
        server._SUP["events"] = []

    def tearDown(self):
        server.STATE_DIR, server.MAPS_DIR = self.olds
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_view_is_empty_before_anything_is_queued(self):
        v = server._worklist_view()
        self.assertEqual(v["items"], [])
        self.assertEqual(v["max"], worklist.MAX_QUEUE)
        self.assertFalse(v["running"])

    def test_a_queued_film_with_no_map_shows_as_unscanned(self):
        wl = worklist.new_list()
        worklist.add(wl, "/Media/Movies/Arrival (2016).mkv", "PG-13")
        worklist.save(wl, worklist.list_path(self.tmp))
        v = server._worklist_view()
        self.assertEqual(v["items"][0]["state"], "unscanned")
        self.assertEqual(v["items"][0]["tier"], "PG-13")
        self.assertEqual(v["items"][0]["name"], "Arrival (2016).mkv")

    def test_the_event_ring_is_bounded(self):
        """An unbounded log on a long overnight batch is a memory leak in a process that has to
        survive until morning."""
        for i in range(server.MAX_EVENTS + 50):
            server._record_event("tick", {"i": i})
        self.assertEqual(len(server._SUP["events"]), server.MAX_EVENTS)
        self.assertEqual(server._SUP["events"][-1]["detail"]["i"], server.MAX_EVENTS + 49)

    def test_the_supervisor_is_not_created_at_import(self):
        """Importing this module must not begin downloading a 33 GB film."""
        self.assertIsNone(server._SUP["supervisor"])

    def test_the_supervisor_is_created_lazily_and_only_once(self):
        a = server.supervisor()
        b = server.supervisor()
        self.assertIs(a, b)



class StatePayloadShapeTests(unittest.TestCase):
    """The app decodes `queue` as an ARRAY of films. Publishing the work list under the same key
    replaced an array with an object and broke the decode outright — which is the one mercy, because
    a shape change that merely degrades is the kind that ships."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.olds = server.STATE_DIR, server.MAPS_DIR
        server.STATE_DIR = self.tmp
        server.MAPS_DIR = os.path.join(self.tmp, "maps")
        os.makedirs(server.MAPS_DIR, exist_ok=True)

    def tearDown(self):
        server.STATE_DIR, server.MAPS_DIR = self.olds
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_queue_stays_an_array_and_the_worklist_is_its_own_key(self):
        state = server.build_state()
        state["worklist"] = server._worklist_view()
        self.assertIsInstance(state["queue"], list)
        self.assertIsInstance(state["worklist"], dict)

    def test_they_describe_different_things(self):
        """`queue` is what has been scanned; `worklist` is what Adam picked. A film can be in one and
        not the other in both directions."""
        self.assertIn("items", server._worklist_view())
        self.assertIn("max", server._worklist_view())



class ManualMomentTests(unittest.TestCase):
    """Adding a moment by hand matters more than editing a box: a loose box is visible on its own
    card, while a region the detector never saw produces no card at all."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.olds = server.STATE_DIR, server.MAPS_DIR
        server.STATE_DIR = self.tmp
        server.MAPS_DIR = os.path.join(self.tmp, "maps")
        os.makedirs(server.MAPS_DIR, exist_ok=True)
        sm = segmap.new_map("fp1", "a.mkv", 100.0, "24000/1001", 3840, 2160)
        sm["media"]["total_frames"] = 2400
        sm["shots"] = [[0, 1200], [1200, 2400]]
        sm["moments"] = []
        segmap.save(sm, segmap.map_path(server.MAPS_DIR, "fp1"), "t")

    def tearDown(self):
        server.STATE_DIR, server.MAPS_DIR = self.olds
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _load(self):
        return segmap.load(segmap.map_path(server.MAPS_DIR, "fp1"))[0]

    def test_a_manual_moment_is_born_decided_and_attributed(self):
        """Adam told us what it is by creating it. `me` as the source is what lets the accuracy
        harness tell hand-found regions from detected ones."""
        ok, why, mid = server.add_manual_moment("fp1", "nudity", 100, 200,
                                               label="FEMALE_BREAST_EXPOSED")
        self.assertTrue(ok, why)
        m = self._load()["moments"][0]
        self.assertEqual(m["id"], mid)
        self.assertEqual(m["decision"], "blackout")
        self.assertEqual(m["decision_source"], "me")
        self.assertEqual(m["sources"], ["me"])
        self.assertTrue(m["manual"])

    def test_an_ai_source_is_recorded_apart_from_me(self):
        """Task B (2026-12-26): a span an AI reasoned onto the timeline must stay tellable apart
        from one Adam scrubbed to himself — the same reason the accuracy harness exists."""
        ok, why, _mid = server.add_manual_moment("fp1", "language", 100, 110, source="ai")
        self.assertTrue(ok, why)
        m = self._load()["moments"][0]
        self.assertEqual(m["sources"], ["ai"])
        self.assertEqual(m["decision_source"], "ai")
        self.assertIn("VidAngel", m["note"])

    def test_a_junk_source_is_refused(self):
        ok, why, _m = server.add_manual_moment("fp1", "nudity", 100, 200, source="robot")
        self.assertFalse(ok)
        self.assertIn("me", why)

    def test_it_still_gates_because_created_is_not_confirmed(self):
        server.add_manual_moment("fp1", "nudity", 100, 200)
        self.assertEqual(self._load()["moments"][0]["bucket"], "review")

    def test_a_hand_drawn_box_becomes_an_observation(self):
        """So the renderer's track builder uses it with no special case."""
        server.add_manual_moment("fp1", "nudity", 100, 200, box=[0.3, 0.4, 0.2, 0.25])
        self.assertEqual(self._load()["moments"][0]["observations"],
                         [[100, 0.3, 0.4, 0.2, 0.25]])

    def test_it_lands_in_the_right_shot(self):
        server.add_manual_moment("fp1", "nudity", 1500, 1600)
        self.assertEqual(self._load()["moments"][0]["shot_id"], 1)

    def test_language_defaults_to_a_mute_not_a_box(self):
        server.add_manual_moment("fp1", "language", 100, 110)
        self.assertEqual(self._load()["moments"][0]["decision"], "mute")

    def test_an_inert_decision_is_refused(self):
        ok, why, _mid = server.add_manual_moment("fp1", "nudity", 100, 200, decision="mute")
        self.assertFalse(ok)
        self.assertIn("does nothing", why)

    def test_frames_outside_the_film_are_refused(self):
        ok, why, _m = server.add_manual_moment("fp1", "nudity", 2300, 9000)
        self.assertFalse(ok)
        self.assertIn("outside the film", why)

    def test_an_inverted_span_is_refused(self):
        ok, why, _m = server.add_manual_moment("fp1", "nudity", 500, 400)
        self.assertFalse(ok)
        self.assertIn("after start", why)

    def test_an_unknown_category_is_refused(self):
        self.assertFalse(server.add_manual_moment("fp1", "vibes", 10, 20)[0])

    def test_moments_stay_in_frame_order(self):
        server.add_manual_moment("fp1", "nudity", 900, 950)
        server.add_manual_moment("fp1", "nudity", 100, 150)
        self.assertEqual([m["start_frame"] for m in self._load()["moments"]], [100, 900])

    def test_ids_do_not_collide(self):
        a = server.add_manual_moment("fp1", "nudity", 100, 150)[2]
        b = server.add_manual_moment("fp1", "nudity", 900, 950)[2]
        self.assertNotEqual(a, b)

    def test_a_manual_moment_can_be_deleted(self):
        _ok, _w, mid = server.add_manual_moment("fp1", "nudity", 100, 150)
        ok, why = server.delete_manual_moment("fp1", mid)
        self.assertTrue(ok, why)
        self.assertEqual(self._load()["moments"], [])

    def test_a_DETECTED_moment_cannot_be_deleted(self):
        """It is evidence. Dismissing it is what doesnt_count is for, and deleting it would lose the
        fact that the detector saw something there — exactly what measuring a false positive needs."""
        sm = self._load()
        sm["moments"] = [segmap.new_moment("m0000", "nudity", "X", 10, 20, 0)]
        segmap.save(sm, segmap.map_path(server.MAPS_DIR, "fp1"), "t")
        ok, why = server.delete_manual_moment("fp1", "m0000")
        self.assertFalse(ok)
        self.assertIn("dismissed, not deleted", why)
        self.assertEqual(len(self._load()["moments"]), 1)



class TrimActionTests(unittest.TestCase):
    """The decider's trim handles, 2026-12-26: the first way to change a moment's bounds at all.
    A moment that started or ended the wrong frame had nowhere to be fixed — boxes and decisions
    had cards, bounds had nothing."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.olds = server.STATE_DIR, server.MAPS_DIR
        server.STATE_DIR = self.tmp
        server.MAPS_DIR = os.path.join(self.tmp, "maps")
        os.makedirs(server.MAPS_DIR, exist_ok=True)
        sm = segmap.new_map("fp1", "a.mkv", 100.0, "24000/1001", 3840, 2160)
        sm["media"]["total_frames"] = 2400
        sm["shots"] = [[0, 1200], [1200, 2400]]
        m = segmap.new_moment("m0001", "nudity", "X", 500, 600, 0)
        m["peak_frame"] = 550
        sm["moments"] = [m]
        segmap.save(sm, segmap.map_path(server.MAPS_DIR, "fp1"), "t")

    def tearDown(self):
        server.STATE_DIR, server.MAPS_DIR = self.olds
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _load(self):
        return segmap.load(segmap.map_path(server.MAPS_DIR, "fp1"))[0]

    def _trim(self, a, b, mid="m0001"):
        return server._trim_action({"fingerprint": "fp1", "moment": mid,
                                    "start_frame": a, "end_frame": b})

    def test_it_moves_the_bounds(self):
        payload, code = self._trim(520, 640)
        self.assertEqual(code, 200, payload)
        m = self._load()["moments"][0]
        self.assertEqual((m["start_frame"], m["end_frame"]), (520, 640))

    def test_the_peak_frame_follows_the_trim(self):
        """The card opens on peak_frame and the filmstrip spreads over start..end; a peak left
        outside the new bounds would point the reviewer at a frame the moment no longer covers."""
        self._trim(560, 700)
        self.assertEqual(self._load()["moments"][0]["peak_frame"], 560)
        self._trim(300, 520)
        self.assertEqual(self._load()["moments"][0]["peak_frame"], 519)

    def test_a_peak_inside_the_new_bounds_is_left_alone(self):
        self._trim(400, 700)
        self.assertEqual(self._load()["moments"][0]["peak_frame"], 550)

    def test_frames_outside_the_film_are_refused(self):
        payload, code = self._trim(2300, 9000)
        self.assertEqual(code, 400)
        self.assertIn("outside the film", payload["error"])
        self.assertEqual((self._load()["moments"][0]["start_frame"],
                          self._load()["moments"][0]["end_frame"]), (500, 600))

    def test_an_inverted_span_is_refused(self):
        payload, code = self._trim(600, 500)
        self.assertEqual(code, 400)
        self.assertIn("after start", payload["error"])

    def test_a_missing_moment_is_a_404(self):
        payload, code = self._trim(100, 200, mid="m9999")
        self.assertEqual(code, 404)
        self.assertIn("no moment", payload["error"])

    def test_a_missing_film_or_moment_is_refused(self):
        self.assertEqual(server._trim_action({"moment": "m1"})[1], 400)
        self.assertEqual(server._trim_action({"fingerprint": "fp1"})[1], 400)

    def test_frames_must_be_numbers(self):
        self.assertEqual(server._trim_action({"fingerprint": "fp1", "moment": "m0001",
                                              "start_frame": "x", "end_frame": 200})[1], 400)



class TranscriptEndpointTests(_Maps):
    """The whole dialogue at review time, and a phrase muted by a person or the AI."""

    DOC = {"transcription": [
        {"tokens": [{"text": " Nice", "offsets": {"from": 0, "to": 300}, "t_dtw": 30, "p": 0.9},
                    {"text": " pair", "offsets": {"from": 350, "to": 600}, "t_dtw": 60, "p": 0.9},
                    {"text": " of", "offsets": {"from": 620, "to": 700}, "t_dtw": 70, "p": 0.9},
                    {"text": " headlights.", "offsets": {"from": 720, "to": 1400}, "t_dtw": 140,
                     "p": 0.9}]},
        {"tokens": [{"text": " Thanks.", "offsets": {"from": 4000, "to": 4500}, "t_dtw": 450,
                     "p": 0.9}]}]}

    def setUp(self):
        super().setUp()
        import transcript as tr
        self.tr = tr
        self._scratch = tr.SCRATCH
        tr.SCRATCH = os.path.join(self.d, "scratch")
        wd = os.path.join(tr.SCRATCH, "pass1", "A Film")
        os.makedirs(wd)
        with open(os.path.join(wd, "transcript.json"), "w") as f:
            json.dump(self.DOC, f)

    def tearDown(self):
        self.tr.SCRATCH = self._scratch
        super().tearDown()

    def test_get_returns_lines_of_words(self):
        payload, code = server.transcript_get("fp1")
        self.assertEqual(code, 200, payload)
        self.assertEqual([l["text"] for l in payload["lines"]], ["Nice pair of headlights.", "Thanks."])
        self.assertEqual(payload["words"][3]["t"], "headlights.")

    def test_a_person_mutes_a_phrase_and_it_is_decided_and_marked(self):
        ok, why, mid = server.transcript_mute("fp1", 0, 3, "double meaning")
        self.assertTrue(ok, why)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        m = [x for x in sm["moments"] if x["id"] == mid][0]
        self.assertEqual((m["label"], m["decision"], m["decision_source"], m["words"]),
                         ("innuendo", "mute", "me", [0, 3]))
        marks = server.transcript_get("fp1")[0]["marks"]
        self.assertEqual(marks["2"]["moment"], mid)

    def test_the_ai_is_recorded_as_the_ai(self):
        ok, why, mid = server.transcript_mute("fp1", 4, 4, "sarcastic sexual reply", source="ai")
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual([x for x in sm["moments"] if x["id"] == mid][0]["decision_source"], "ai")

    def test_no_reason_no_mute(self):
        self.assertFalse(server.transcript_mute("fp1", 0, 3, "")[0])

    def test_unmute_removes_it_and_a_detected_moment_cannot_be_unmuted_away(self):
        ok, _why, mid = server.transcript_mute("fp1", 0, 3, "x")
        self.assertTrue(server.delete_manual_moment("fp1", mid)[0])
        self.assertFalse(server.delete_manual_moment("fp1", "m1")[0])

    def test_reading_the_transcript_is_what_releases_the_submit_gate(self):
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        for m in sm["moments"]:
            m["decision"] = "blackout" if m["category"] == "nudity" else "mute"
        sm["needs_transcript_review"] = True
        segmap.save(sm, segmap.map_path(self.d, "fp1"))
        row = [r for r in server.build_state()["queue"] if r["fingerprint"] == "fp1"][0]
        self.assertTrue(row["transcript_pending"])
        payload, _ = server.transcript_get("fp1")
        self.assertEqual((payload["required"], payload["reviewed"]), (True, None))
        ok, why = server.transcript_mark_read("fp1", "me")
        self.assertTrue(ok, why)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertTrue(segmap.ready_for_pass2(sm)[0])
        self.assertEqual(sm["transcript_review"]["by"], "me")

    def test_only_a_person_or_the_ai_can_mark_it_read(self):
        self.assertFalse(server.transcript_mark_read("fp1", "asr")[0])

    def test_a_film_with_no_transcript_says_so(self):
        self.tr.SCRATCH = os.path.join(self.d, "nowhere")
        payload, code = server.transcript_get("fp1")
        self.assertEqual(code, 404)
        self.assertIn("no transcript", payload["error"])



class WholeScreenPreviewTests(unittest.TestCase):
    """The review card shows what the render will paint. Since 2026-12-27 that is the whole
    picture for a moment decided "black screen" (with or without the mute) and nothing for any
    other: there is no box, body cover or face cut-out to preview."""

    SM = {"media": {"width": 1000, "height": 1000, "active_area": [1000, 800, 0, 100]},
          "extraction": {"stride": 12}}

    def _m(self, decision):
        return {"id": "m1", "category": "nudity", "decision": decision, "start_frame": 0,
                "end_frame": 48, "peak_frame": 12, "observations": [[12, 0.42, 0.4, 0.06, 0.06]],
                "bodies": [[12, 0.3, 0.1, 0.3, 0.85]], "faces": [[12, 0.4, 0.12, 0.08, 0.12]],
                "coarse_boxes": [[0.4, 0.4, 0.1, 0.1]]}

    def test_a_blacked_out_moment_previews_the_whole_picture(self):
        for decision in ("blackout", "blackout+mute"):
            self.assertEqual(server._mask_boxes(self._m(decision), self.SM),
                             [[0.0, 0.1, 1.0, 0.8]], decision)

    def test_an_undecided_or_dismissed_moment_previews_nothing(self):
        for decision in ("pending", "doesnt_count"):
            self.assertEqual(server._mask_boxes(self._m(decision), self.SM), [], decision)

    def test_a_map_with_no_dimensions_previews_nothing_rather_than_dividing_by_zero(self):
        self.assertEqual(server._mask_boxes(self._m("blackout"), {"media": {}}), [])


class ReviewProxyTests(unittest.TestCase):
    """The app's player plays the scan's review proxy, because AVFoundation cannot open the MKV
    the film is. The state names it only when it is really there, in the folder the scan itself
    would use — and it must be a path /api/asset agrees to serve."""

    def setUp(self):
        import runners
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._scratch = runners.SCRATCH
        runners.SCRATCH = self.tmp
        self.addCleanup(setattr, runners, "SCRATCH", self._scratch)
        self.name = "Some Film (2011) [2160p HDR10+ DV & more].mkv"

    def _make(self):
        import runners
        d = runners.film_dir(self.tmp, self.name)
        os.makedirs(d)
        p = os.path.join(d, "proxy.mp4")
        with open(p, "wb") as f:
            f.write(b"\x00" * 16)
        return p

    def test_no_proxy_until_the_scan_has_written_one(self):
        self.assertIsNone(server._proxy_view({"source_name": self.name}))
        self.assertIsNone(server._proxy_view(None))
        self.assertIsNone(server._proxy_view({}))

    def test_the_proxy_is_found_in_the_scans_own_folder(self):
        p = self._make()
        self.assertEqual(server._proxy_view({"source_name": self.name}), p)

    def test_the_named_proxy_is_one_the_asset_route_serves(self):
        p = self._make()
        real, ctype, code = server.asset_get(server._proxy_view({"source_name": self.name}))
        self.assertEqual((code, ctype), (200, "video/mp4"))
        self.assertEqual(real, os.path.realpath(p))

    def test_the_folder_rule_is_the_runners_own(self):
        import runners
        self.assertEqual(runners.film_dir("/s", "/x/y/A Film (2001).mkv"), "/s/pass1/A Film (2001)")
        self.assertEqual(runners.film_dir("/s", ""), "/s/pass1/film")


class TestCoverageInTheState(_Maps):
    """The strip ships inside the poll. It is the only instrument that can surface a MISSED region,
    so a poll that silently omits it would remove the app's only defence against a false negative."""

    def test_the_poll_carries_a_strip_for_the_selected_film(self):
        st = server.build_state("fp1")
        cov = st["coverage"]
        self.assertIsNotNone(cov)
        self.assertEqual(len(cov["bins"]), server.STRIP_BINS)

    def test_the_rate_goes_out_as_a_rational_pair_not_a_float(self):
        """The map stores '24000/1001' precisely so it is not rounded. 23.976 disagrees with the
        true rate by a whole second about forty minutes in, which is exactly where somebody
        scrubbing for a missed region is looking."""
        cov = server.build_state("fp1")["coverage"]
        self.assertEqual((cov["rate_num"], cov["rate_den"]), (24000, 1001))

    def test_a_film_with_no_moments_reports_a_strip_of_empty_bins(self):
        """The whole film being one gap is a FINDING, not an empty result."""
        sm = segmap.new_map("fp2", "Blank.mkv", 100.0, "24000/1001", 1920, 1080)
        segmap.save(sm, segmap.map_path(self.d, "fp2"))
        cov = server.build_state("fp2")["coverage"]
        self.assertTrue(all(b.get("empty") for b in cov["bins"]))

    def test_the_labels_present_list_drives_the_bulk_menu(self):
        st = server.build_state("fp1")
        self.assertIn("FEMALE_BREAST_EXPOSED", st["labels_present"])

    def test_no_film_selected_carries_no_strip_rather_than_a_fabricated_one(self):
        st = server.build_state("nope")
        self.assertIsNone(st["coverage"])


class TestBulkEndpoint(_Maps):
    def test_an_empty_predicate_selects_nothing_rather_than_everything(self):
        """A bulk apply that defaults to the whole film is a footgun pointed at the film."""
        body, code = server._bulk_action({"fingerprint": "fp1", "action": "count", "predicate": {}})
        self.assertEqual(code, 200)
        self.assertEqual(body["would_change"], 0)

    def test_counting_by_label_matches_the_map(self):
        body, _ = server._bulk_action({"fingerprint": "fp1", "action": "count",
                                       "predicate": {"category": "language"}})
        self.assertEqual(body["would_change"], 2)

    def test_preview_does_not_write(self):
        """The whole value of a preview is that the film is unchanged when the user cancels."""
        server._bulk_action({"fingerprint": "fp1", "action": "preview", "decision": "mute",
                             "predicate": {"category": "language"}})
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertTrue(all((m.get("decision") or "pending") == "pending"
                            for m in sm["moments"]))

    def test_preview_names_what_it_refuses_instead_of_dropping_it(self):
        """A mute renders nothing on a nudity moment. A user who believes 30 moments were muted and
        finds they were not has lost trust in every other number on the screen."""
        body, _ = server._bulk_action({"fingerprint": "fp1", "action": "preview",
                                       "decision": "mute", "predicate": {"category": "nudity"}})
        self.assertEqual(body["would_change"], 0)
        self.assertGreater(body["refused"], 0)
        self.assertIn("renders nothing", body["refused_reason"])

    def test_apply_writes_and_undo_restores_exactly(self):
        server._bulk_action({"fingerprint": "fp1", "action": "apply", "decision": "mute",
                             "predicate": {"category": "language"}})
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual([m["decision"] for m in sm["moments"] if m["category"] == "language"],
                         ["mute", "mute"])
        body, _ = server._bulk_action({"fingerprint": "fp1", "action": "undo"})
        self.assertEqual(body["undone"], 2)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertTrue(all((m.get("decision") or "pending") == "pending"
                            for m in sm["moments"] if m["category"] == "language"))

    def test_undo_with_nothing_to_undo_says_so_rather_than_corrupting(self):
        body, code = server._bulk_action({"fingerprint": "fp1", "action": "undo"})
        self.assertEqual(code, 200)
        self.assertEqual(body["undone"], 0)
        self.assertIn("nothing", body["message"])

    def test_the_undo_depth_reaches_the_app(self):
        server._bulk_action({"fingerprint": "fp1", "action": "apply", "decision": "mute",
                             "predicate": {"category": "language"}})
        self.assertGreaterEqual(server.build_state("fp1")["undo_depth"], 1)

    def test_an_unknown_decision_is_refused_not_written(self):
        body, code = server._bulk_action({"fingerprint": "fp1", "action": "apply",
                                          "decision": "obliterate",
                                          "predicate": {"category": "language"}})
        self.assertEqual(code, 400)
        self.assertIn("unknown decision", body["error"])

    def test_an_unknown_film_is_a_404_not_a_silent_no_op(self):
        _, code = server._bulk_action({"fingerprint": "missing", "action": "count",
                                       "predicate": {"category": "language"}})
        self.assertEqual(code, 404)

    def test_a_predicate_key_the_engine_does_not_know_is_ignored_not_crashed(self):
        """A newer app sending an older engine a field it has never heard of must not take the
        endpoint down — the whole DTO convention exists so the two can drift apart safely."""
        body, code = server._bulk_action({"fingerprint": "fp1", "action": "count",
                                          "predicate": {"category": "language", "colour": "blue"}})
        self.assertEqual(code, 200)
        self.assertEqual(body["would_change"], 2)


class TestBoxEndpoint(_Maps):
    def setUp(self):
        super().setUp()
        self.sm["shots"] = [[0, 150], [150, 350], [350, 600]]
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))

    def test_a_box_lands_on_the_moment_and_is_marked_manual(self):
        """The detector re-derives boxes whenever a threshold changes. A hand-placed box that was
        not marked would be silently overwritten by the process whose job is to overwrite boxes."""
        body, code = server._box_action({"fingerprint": "fp1", "moment": "m0", "frame": 10,
                                         "box": [0.1, 0.2, 0.3, 0.4], "scope": "none"})
        self.assertEqual(code, 200, body)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        m0 = [m for m in sm["moments"] if m["id"] == "m0"][0]
        self.assertTrue(m0.get("manual_box"))
        self.assertTrue(m0.get("tracks"))

    def test_a_malformed_box_is_refused_before_it_reaches_the_map(self):
        for bad in (None, [0.1, 0.2], "0.1,0.2,0.3,0.4", [0.1, 0.2, 0.3, 0.4, 0.5]):
            _, code = server._box_action({"fingerprint": "fp1", "moment": "m0", "box": bad})
            self.assertEqual(code, 400, bad)

    def test_an_unknown_mode_or_scope_is_refused(self):
        _, c1 = server._box_action({"fingerprint": "fp1", "moment": "m0",
                                    "box": [0.1, 0.2, 0.3, 0.4], "mode": "wobble"})
        _, c2 = server._box_action({"fingerprint": "fp1", "moment": "m0",
                                    "box": [0.1, 0.2, 0.3, 0.4], "scope": "sideways"})
        self.assertEqual((c1, c2), (400, 400))

    def test_a_moment_that_is_not_in_this_film_is_a_404(self):
        _, code = server._box_action({"fingerprint": "fp1", "moment": "nope",
                                      "box": [0.1, 0.2, 0.3, 0.4]})
        self.assertEqual(code, 404)

    def test_propagation_is_confined_to_the_moments_own_shot(self):
        """The mask design rests on a moment being confined to one shot so a mask can never bleed
        across a genuine cut by even one frame."""
        body, code = server._box_action({"fingerprint": "fp1", "moment": "m0", "frame": 10,
                                         "box": [0.1, 0.2, 0.3, 0.4], "scope": "both"})
        self.assertEqual(code, 200, body)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        m0 = [m for m in sm["moments"] if m["id"] == "m0"][0]
        frames = [int(k) for k in (m0.get("tracks") or {}).keys() if str(k).lstrip("-").isdigit()]
        if frames:
            self.assertGreaterEqual(min(frames), 0)
            self.assertLess(max(frames), 150)       # shot 0 is [0, 150)


class UndoEscapeTests(_Maps):
    """One moment re-decided by hand after a bulk made every EARLIER bulk permanently unreachable:
    bulk refused, named force=True as the way past, and the HTTP API had no way to say it. Three
    rounds of engine fixes could not resolve that, because the missing piece was in the caller."""

    def _apply(self, decision, **pred):
        return server._bulk_action({"fingerprint": "fp1", "action": "apply",
                                    "decision": decision, "predicate": pred})[0]

    def _undo(self, force=False):
        body = {"fingerprint": "fp1", "action": "undo"}
        if force:
            body["force"] = True
        return server._bulk_action(body)[0]

    def _drift(self, mid, decision):
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        for m in sm["moments"]:
            if m["id"] == mid:
                m["decision"], m["decision_source"] = decision, "me"
        segmap.save(sm, segmap.map_path(self.d, "fp1"))

    def test_a_drifted_moment_no_longer_pins_the_stack_forever(self):
        self._apply("mute", category="language")
        self._drift("m1", "skip")
        first = self._undo()
        self.assertTrue(first["needs_force"])
        self.assertGreaterEqual(server.build_state("fp1")["undo_depth"], 1)
        forced = self._undo(force=True)
        self.assertGreaterEqual(forced["undone"], 1)
        self.assertEqual(server.build_state("fp1")["undo_depth"], 0)

    def test_the_app_is_told_when_force_would_help(self):
        """The refusal carries the count, so a confirm can say how many of his own decisions it is
        about to overwrite."""
        self._apply("mute", category="language")
        self._drift("m1", "skip")
        self.assertTrue(self._undo()["needs_force"])

    def test_an_ordinary_undo_does_not_ask_for_force(self):
        self._apply("mute", category="language")
        got = self._undo()
        self.assertFalse(got["needs_force"])
        self.assertEqual(got["undone"], 2)

    def test_the_restored_count_comes_from_the_record_not_from_decided_moments(self):
        """Diffing decided counts reported 0 restored when three moments went back to `blackout`:
        restoring to a non-pending value does not change how many moments are decided, so the only
        case the count could see was a restore to `pending`."""
        self._apply("blackout", category="nudity")
        self._apply("blackout+mute", category="nudity")
        got = self._undo()
        self.assertGreater(got["undone"], 0)
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertIn("blackout", [m.get("decision") for m in sm["moments"]])

    def test_the_stack_is_passed_so_the_shadow_check_is_not_inert(self):
        """Without it bulk's shadow check has nothing to consult on any path in this repo, and an
        out-of-order undo writes a record's `before` over moments a newer bulk decided."""
        import inspect
        src = inspect.getsource(server._bulk_action)
        self.assertIn("stack=_UNDO.get(fp)", src)


class SubmitGateTests(_Maps):
    """Submitting a review is the step the whole two-pass design turns on: it is the only thing
    that puts a film on the durable work list a separate daemon drains, and therefore the only
    thing that lets Pass 2 run while the next film is being reviewed. The app had no control for
    it at all — it could scan a film and review it and never render it."""

    def _submit(self):
        import json as _json

        class Fake(object):
            pass
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        ready, reason = segmap.ready_for_pass2(sm)
        return ready, reason

    def test_a_film_with_undecided_moments_is_refused(self):
        """The engine is the authority, not the button. A UI that only hid the control would still
        let a scripted or stale client push an unreviewed film into the render queue."""
        ready, reason = self._submit()
        self.assertFalse(ready)
        self.assertTrue(reason)

    def test_a_fully_decided_film_is_accepted(self):
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        for m in sm["moments"]:
            m["decision"] = "doesnt_count"
            m["decision_source"] = "me"
        segmap.save(sm, segmap.map_path(self.d, "fp1"))
        ready, reason = self._submit()
        self.assertTrue(ready, reason)

    def test_a_decision_that_renders_nothing_still_fails_the_gate(self):
        """"Decided but renders nothing" is indistinguishable in the UI from "reviewed and
        approved", and it is the more dangerous of the two."""
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        for m in sm["moments"]:
            m["decision"] = "mute" if m["category"] == "nudity" else "doesnt_count"
            m["decision_source"] = "me"
        segmap.save(sm, segmap.map_path(self.d, "fp1"))
        ready, reason = self._submit()
        self.assertFalse(ready)


class QueueComesFromTheWorklistTests(unittest.TestCase):
    """A film has no segment map until Pass 1 has scanned it, so a queue built from maps shows an
    added film only after the very step it was queued for. The "add a film" control appeared to do
    nothing — the row the user had just created was simply absent, which reads as a failed click."""

    def setUp(self):
        import os
        import shutil
        import tempfile
        self.d = tempfile.mkdtemp()
        self._sd, self._md = server.STATE_DIR, server.MAPS_DIR
        server.STATE_DIR = self.d
        server.MAPS_DIR = os.path.join(self.d, "maps")
        os.makedirs(server.MAPS_DIR)
        self._rm = shutil.rmtree

    def tearDown(self):
        server.STATE_DIR, server.MAPS_DIR = self._sd, self._md
        server._SELECTED["fingerprint"] = None
        self._rm(self.d, ignore_errors=True)

    def _queue(self, *specs):
        wl = worklist.new_list()
        for path, tier in specs:
            worklist.add(wl, path, tier)
        worklist.save(wl, worklist.list_path(self.d))
        return wl

    def test_a_film_with_no_map_appears_in_the_queue_immediately(self):
        self._queue(("/Media/Movies/A New Film (2020).mkv", "PG"))
        rows = server.build_state()["queue"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["state"], "unscanned")
        self.assertEqual(rows[0]["tier"], "PG")

    def test_the_tier_chosen_when_adding_is_the_tier_shown(self):
        self._queue(("/Media/a.mkv", "G"), ("/Media/b.mkv", "PG-13"))
        tiers = [r["tier"] for r in server.build_state()["queue"]]
        self.assertEqual(tiers, ["G", "PG-13"])

    def test_a_failed_scan_carries_its_reason_to_the_app(self):
        """"failed" with no reason is a dead end for anyone trying to fix it."""
        wl = self._queue(("/Media/broken.mkv", "PG"))
        wl["items"][0]["note"] = "scan failed: probe refused a Profile 5 source"
        worklist.save(wl, worklist.list_path(self.d))
        row = server.build_state()["queue"][0]
        self.assertIn("Profile 5", row["note"])

    def test_a_map_with_no_worklist_entry_is_still_listed(self):
        """A film can be removed from the queue while its map survives, and dropping it here would
        hide a review somebody has already done."""
        sm = segmap.new_map("orphan", "Orphan.mkv", 100.0, "24000/1001", 1920, 1080)
        segmap.save(sm, segmap.map_path(server.MAPS_DIR, "orphan"))
        self._queue(("/Media/a.mkv", "PG"))
        names = [r.get("source_name") for r in server.build_state()["queue"]]
        self.assertIn("Orphan.mkv", names)
        self.assertEqual(len(names), 2)

    def test_an_empty_queue_and_no_maps_reports_idle(self):
        self.assertEqual(server.build_state()["status"], "idle")


class CalibrationPanelTests(unittest.TestCase):
    """The panel exists because a calibration that silently disables a label is indistinguishable
    from a film with nothing in it. The posture belongs in it for the same reason."""

    def setUp(self):
        import calibration
        self.d = tempfile.mkdtemp()
        self._real = server.STATE_DIR
        server.STATE_DIR = self.d
        self.calibration = calibration

    def tearDown(self):
        server.STATE_DIR = self._real
        shutil.rmtree(self.d, ignore_errors=True)

    def _write(self, cal):
        self.calibration.save(cal, self.calibration.calibration_path(self.d))

    def test_the_panel_names_the_posture_it_is_reporting(self):
        """"review" means "opens dismissed" under budget-first and "opens covered, you decide" under
        recall-first. A list of verdicts with no posture attached cannot be acted on."""
        self._write({"schema": 1, "mode": "recall", "labels": {
            "BUTTOCKS_EXPOSED": {"verdict": "review", "floor": 0.25, "why": "keeps all 43"}}})
        self.assertEqual(server._calibration_view()["mode"], "recall")

    def test_a_calibration_written_before_the_mode_key_reports_budget(self):
        """Adam's live calibration has no mode key, and it is a budget-first calibration."""
        self._write({"schema": 1, "labels": {
            "MALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None, "why": "0 true of 32"}}})
        self.assertEqual(server._calibration_view()["mode"], "budget")

    def test_no_calibration_is_still_reported_as_the_built_in_floors(self):
        view = server._calibration_view()
        self.assertFalse(view["applied"])
        self.assertIn("built-in floors", view["detail"])


class AdjudicationWriteTests(_Maps):
    """An AI may answer a card through this route. Everything here guards what it must not do:
    pretend to be Adam, clear the render gate by being uncertain, or write an unattributable verdict."""

    def test_an_ai_verdict_is_attributed_to_ai_and_not_to_me(self):
        """The whole value of decision_source is that a later reader can tell who decided. A verdict
        from a vision model that saw one 640 px crop is not a person watching the film."""
        ok, why, changed = server.apply_decision(
            "fp1", "blackout", moment_id="m0", source="ai", reason="a bare breast, centre frame")
        self.assertTrue(ok, why)
        m = segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"][0]
        self.assertEqual((m["decision"], m["decision_source"]), ("blackout", "ai"))
        self.assertEqual(m["adjudication"]["by"], "ai")
        self.assertIn("bare breast", m["adjudication"]["reason"])

    def test_the_app_still_gets_exactly_what_it_always_got(self):
        """The app sends no source, no reason and no confidence. A change in this route's defaults
        would silently re-attribute every decision Adam makes by hand."""
        server.apply_decision("fp1", "blackout", moment_id="m0")
        m = segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"][0]
        self.assertEqual(m["decision_source"], "me")
        self.assertNotIn("adjudication", m)

    def test_an_unknown_source_is_refused_rather_than_stored(self):
        """A typo'd source reads as "not a human decision" for the rest of the film's life, so the
        next bulk rule would overwrite work that was meant to be attributed to a person."""
        ok, why, _c = server.apply_decision("fp1", "blackout", moment_id="m0", source="adam")
        self.assertFalse(ok)
        self.assertIn("unknown decision source", why)
        m = segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"][0]
        self.assertEqual(m["decision"], "pending")

    def test_unsure_writes_no_decision_at_all(self):
        """"I cannot tell" is a first-class outcome and this is what it does to the film: nothing. A
        forced binary produces confident wrong answers, and the confident wrong answer here ships."""
        ok, why, changed = server.apply_decision(
            "fp1", "unsure", moment_id="m0", source="ai", reason="the box is mostly shadow")
        self.assertTrue(ok, why)
        m = segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"][0]
        self.assertEqual(m["decision"], "pending")
        self.assertIsNone(m["decision_source"])
        self.assertEqual(m["adjudication"]["verdict"], "unsure")

    def test_an_unsure_moment_still_blocks_the_render(self):
        """The strongest guarantee in the pipeline is that a pending gating moment stops Pass 2. An
        unsure verdict inherits it instead of becoming a note nobody reads."""
        server.apply_decision("fp1", "unsure", moment_id="m0", source="ai", reason="cannot tell")
        sm = segmap.load(segmap.map_path(self.d, "fp1"))[0]
        self.assertFalse(segmap.ready_for_pass2(sm)[0])

    def test_a_decision_that_renders_nothing_is_still_refused_from_this_route(self):
        """`mute` on a nudity moment silenced 16.7 seconds of dialogue and left the nudity visible
        while every gate reported ready. An AI client is no more trusted here than a UI bug was."""
        ok, why, _c = server.apply_decision("fp1", "mute", moment_id="m0", source="ai",
                                            reason="sounds bad")
        self.assertFalse(ok)
        self.assertIn("refused", why)

    def test_the_state_payload_says_how_much_an_ai_answered_and_what_it_could_not(self):
        """The number that matters to a person is "how many did a machine answer, and how many did it
        hand back to me"."""
        server.apply_decision("fp1", "blackout", moment_id="m0", source="ai", reason="clear")
        server.apply_decision("fp1", "unsure", moment_id="m1", source="ai", reason="cannot tell")
        view = server.build_state("fp1")["adjudication"]
        self.assertEqual(view, {"decided_by_ai": 1, "unsure": 1})

    def test_an_unsure_record_stops_being_counted_once_somebody_decides(self):
        """The record stays for the audit trail, but the moment is no longer waiting for anybody."""
        server.apply_decision("fp1", "unsure", moment_id="m1", source="ai", reason="cannot tell")
        server.apply_decision("fp1", "mute", moment_id="m1")
        view = server.build_state("fp1")["adjudication"]
        self.assertEqual(view["unsure"], 0)
        m = [x for x in segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"]
             if x["id"] == "m1"][0]
        self.assertEqual(m["adjudication"]["verdict"], "unsure")
        self.assertEqual(m["decision"], "mute")

    def test_unsure_is_refused_on_a_moment_that_is_already_answered(self):
        """Live-caught 2026-09-24 in an end-to-end run: an unsure recorded after a blackout left the
        map reading decision=blackout with verdict=unsure beside it and the REASON FOR THE BOX GONE,
        because `adjudication` is one field and the last writer wins. It also buys nothing — an
        answered moment blocks no render — so it is refused with the two moves that do work."""
        server.apply_decision("fp1", "blackout", moment_id="m0", source="ai", reason="bare breast")
        ok, why, _c = server.apply_decision("fp1", "unsure", moment_id="m0", source="ai",
                                            reason="second thoughts")
        self.assertFalse(ok)
        self.assertIn("already carries", why)
        m = segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"][0]
        self.assertEqual(m["adjudication"]["reason"], "bare breast")
        self.assertEqual(m["decision"], "blackout")

    def test_clearing_to_pending_reopens_it_for_an_unsure_verdict(self):
        """The escape the refusal names has to work, or the refusal is a dead end."""
        server.apply_decision("fp1", "blackout", moment_id="m0", source="ai", reason="bare breast")
        server.apply_decision("fp1", "pending", moment_id="m0")
        ok, why, _c = server.apply_decision("fp1", "unsure", moment_id="m0", source="ai",
                                           reason="mostly shadow")
        self.assertTrue(ok, why)
        m = segmap.load(segmap.map_path(self.d, "fp1"))[0]["moments"][0]
        self.assertEqual(m["adjudication"]["verdict"], "unsure")
        self.assertEqual(m["decision"], "pending")


class CalibrationEvidenceOnTheStateTests(unittest.TestCase):
    """The panel's verdicts, checked against the judged store on every poll.

    WHY ON THE POLL AT ALL, when preflight already asks the same question: preflight fires once, at the
    arm gate, into a terminal. This is read while Adam is working the review queue, which is the moment
    a verdict he cannot trust is actually costing him something. The panel exists to say out loud what
    the calibration decided; a verdict its own evidence no longer supports belongs in that sentence.

    Measured 2026-09-24: 0.5 ms for the store read and 0.07 ms for the audit, per poll. The poll rule
    in this module is about NAS and FTP I/O — a cold cache during an outage hanging every poll for the
    duration — and a local file of a few hundred rows is not that."""

    LIVE = {
        "FEMALE_BREAST_EXPOSED": {"verdict": "mask", "floor": 0.60, "why": "masks at 0.60"},
        "BUTTOCKS_EXPOSED": {"verdict": "review", "floor": 0.35, "why": "43 true / 57 false"},
        "MALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None, "why": "0 true of 32"},
    }

    def setUp(self):
        import calibration
        import verify
        self.calibration = calibration
        self.verify = verify
        self.d = tempfile.mkdtemp()
        self._real = server.STATE_DIR
        server.STATE_DIR = self.d
        # THE FROZEN 2026-09-24 EVIDENCE these findings were measured on. The live store grows with
        # every judging session; on 2026-10-05 the first one added judged-true MALE_GENITALIA_EXPOSED
        # rows, so the live audit correctly started reporting a SECOND contradiction (an "off" label
        # with true positives) — a real finding, and not the one these tests pin.
        self._real_store = verify.DEFAULT_STORE
        verify.DEFAULT_STORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
            __file__))), "judged_labels.2026-09-24.json")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def tearDown(self):
        server.STATE_DIR = self._real
        self.verify.DEFAULT_STORE = self._real_store

    def write(self, labels, mode="budget"):
        cal = {"schema": self.calibration.SCHEMA_VERSION, "source": "test", "judged_total": 363,
               "mode": mode, "labels": labels}
        self.calibration.save(cal, self.calibration.calibration_path(self.d))
        return cal

    def test_the_drift_rides_out_with_the_verdicts(self):
        """MEASURED against engine/judged_labels.json, through the real view function: the mask verdict
        at 0.60 gives precision 0.73 on the store as it stands, and the field says so beside the row
        that announces the verdict."""
        self.write(self.LIVE)
        view = server._calibration_view()
        bad = [f for f in view["evidence"] if f["contradicts"]]
        self.assertEqual([f["label"] for f in bad], ["FEMALE_BREAST_EXPOSED"])
        self.assertEqual(bad[0]["kind"], "precision")
        self.assertIn("precision 0.73", bad[0]["detail"])

    def test_it_is_audited_against_the_posture_the_file_records(self):
        """The same verdicts under recall-first are three contradictions rather than one, because that
        posture promises every judged true detection. A panel that audited against a preferred posture
        instead of the recorded one would report drift on every budget-first calibration ever written."""
        self.write(self.LIVE)
        budget = len([f for f in server._calibration_view()["evidence"] if f["contradicts"]])
        self.write(self.LIVE, mode="recall")
        recall = [f for f in server._calibration_view()["evidence"] if f["contradicts"]]
        self.assertEqual(budget, 1)
        self.assertEqual(sorted(f["kind"] for f in recall), ["precision", "recall", "recall"])

    def test_a_store_that_cannot_be_read_says_so_instead_of_reporting_nothing(self):
        """The defect this whole field exists to prevent, reimplemented inside its own fix, is what an
        empty list here would be: a calibration checked against nothing is indistinguishable from one
        that checks out. It has to say which."""
        cal = self.write(self.LIVE)
        got = server._calibration_evidence(cal, store_path=os.path.join(self.d, "absent.json"))
        self.assertEqual([f["kind"] for f in got], ["no_store"])
        self.assertFalse(got[0]["contradicts"])

    def test_a_malformed_store_cannot_break_the_poll_and_cannot_read_as_clean(self):
        """/api/state answering 500 forty times a minute is worse than an audit that did not run, so
        this is caught — and then reported, for the same reason as above. The fixture is a store whose
        rows are integers, which is what a half-written or hand-edited file looks like."""
        cal = self.write(self.LIVE)
        p = os.path.join(self.d, "junk.json")
        with open(p, "w") as fh:
            json.dump({"d1": 5}, fh)
        got = server._calibration_evidence(cal, store_path=p)
        self.assertEqual([f["kind"] for f in got], ["unavailable"])
        self.assertIn("could not be audited", got[0]["detail"])

    def test_no_calibration_carries_no_evidence_field_to_argue_with(self):
        """With no calibration there are no verdicts, so there is nothing to contradict. The panel
        already says "none — built-in floors" and adding a findings list to that would be noise."""
        self.assertNotIn("evidence", server._calibration_view())

    def test_the_whole_payload_still_serialises(self):
        """Every row goes out over JSON on the poll. A tuple or a numpy float in here would 500 the
        endpoint, and the findings are built from floors.judged_curve's arithmetic."""
        self.write(self.LIVE)
        blob = json.loads(json.dumps(server._calibration_view()))
        for f in blob["evidence"]:
            self.assertEqual(sorted(f), ["contradicts", "detail", "kind", "label"])

    def test_a_calibration_that_still_follows_reports_an_empty_list_not_a_missing_key(self):
        """The one case where empty is the honest answer, and the key must still be present: a client
        that has to distinguish "no findings" from "field absent" by key existence would break the
        first time a calibration was correct."""
        import floors
        with open(floors.DEFAULT_JUDGED) as fh:
            by, titles, _n = floors.judged_store_rows(json.load(fh))
        sol = floors.solve_judged(by, titles, mode="recall")
        self.write({lb: {"verdict": v["verdict"], "floor": v["floor"], "why": v["why"]}
                    for lb, v in sol.items()}, mode="recall")
        view = server._calibration_view()
        self.assertIn("evidence", view)
        self.assertEqual(view["evidence"], [])


class TestTVLibraryBrowse(unittest.TestCase):
    """The TV arm of /api/library (2026-12-26, Visionary parity): the same endpoint the movie
    browse uses, listing series instead of directories. No map or state dir is involved — every
    NAS touch is behind a seam (transfer.connect / series.*), patched here, so this stays pure
    logic like the rest of this file."""

    def test_the_show_list_rows_are_dirs_carrying_show_paths(self):
        shows = ["Show A (2010)", "Show B (2020)"]
        with mock.patch("transfer.connect") as connect, \
                mock.patch("series.tv_roots", return_value=["/Media/TV-Shows"]), \
                mock.patch("series.list_series", return_value=shows), \
                mock.patch("series.show_path",
                           side_effect=lambda n: "/Media/TV-Shows/%s" % n):
            body, code = server._library_action({"mode": "tv"})
        self.assertEqual(code, 200)
        self.assertIsNone(body["error"])
        self.assertEqual(body["path"], "/Media/TV-Shows")
        self.assertEqual([r["name"] for r in body["rows"]], shows)
        self.assertTrue(all(r["dir"] for r in body["rows"]))
        # Each row's path is the show's full remote location, which is what browsing into it needs.
        self.assertEqual(body["rows"][1]["path"], "/Media/TV-Shows/Show B (2020)")
        # The probe ran: list_series answers [] for an outage and for an empty root alike, so the
        # connection check is what lets the app tell the two apart.
        connect.assert_called_once()

    def test_an_unreachable_nas_reports_an_error_not_an_empty_root(self):
        with mock.patch("transfer.connect", side_effect=OSError("ftp down")):
            body, code = server._library_action({"mode": "tv"})
        self.assertEqual(code, 200)
        self.assertEqual(body["rows"], [])
        self.assertIn("ftp down", body["error"])

    def test_episode_rows_carry_the_full_remote_path_and_the_episode_key(self):
        eps = [{"ep": "S03E07", "name": "S03E07.mkv",
                "path": "/Media/TV-Shows/Show (2010)/Season 3/S03E07.mkv"},
               {"ep": "S03E08", "name": "S03E08.mkv",
                "path": "/Media/TV-Shows/Show (2010)/Season 3/S03E08.mkv"}]
        with mock.patch("series.list_episodes", return_value=eps) as episodes:
            body, code = server._library_action(
                {"mode": "tv", "path": "/Media/TV-Shows/Show (2010)"})
        self.assertEqual(code, 200)
        self.assertIsNone(body["error"])
        # The episode order is series.py's (episode-ordered); the row order must not reshuffle it.
        self.assertEqual([r["ep"] for r in body["rows"]], ["S03E07", "S03E08"])
        # The row path is the exact file the worklist queues — retrieval and send-back, no dir map.
        self.assertEqual(body["rows"][0]["path"], eps[0]["path"])
        episodes.assert_called_once_with("Show (2010)")

    def test_an_unreadable_show_says_so_instead_of_rendering_an_empty_show(self):
        """list_episodes returns None for unreadable and [] for genuinely empty; the None case has
        to surface as an error, or a sleeping NAS looks like a show with no episodes."""
        with mock.patch("series.list_episodes", return_value=None):
            body, code = server._library_action(
                {"mode": "tv", "path": "/Media/TV-Shows/Show (2010)"})
        self.assertEqual(code, 200)
        self.assertEqual(body["rows"], [])
        self.assertIsNotNone(body["error"])

    def test_an_edition_made_here_is_not_offered_as_a_film(self):
        names = ["Drive (2011) [2160p].mkv", "Drive (2011) {edition-Filtered PG} [2160p].mkv", "Drive (2011) {edition-Filtered PG debug reel}.mkv",
                 "Drive (2011) {edition-Theatrical}.mkv"]
        with mock.patch("transfer.connect"), mock.patch("transfer.ftp_listdir_typed", return_value=[(n, 5, False) for n in names]):
            body, _code = server._library_action({"path": "/MediaVolume3/Movies/Drive (2011)"})
        self.assertEqual([r["name"] for r in body["rows"]], [names[0], names[3]])
        wl = worklist.new_list()
        self.assertEqual(worklist.add(wl, "/MediaVolume3/Movies/Drive (2011)/" + names[1])[0], False)
        self.assertEqual(wl["items"], [])

    def test_movies_mode_still_requires_a_path(self):
        """The tv arm must not have made the movie arm's required path optional: a movie browse
        without a path used to be a 400, and silently listing something else would be a new
        surprise with no UI behind it."""
        _, code = server._library_action({})
        self.assertEqual(code, 400)


class CatalogTests(unittest.TestCase):
    """GET /api/catalog: VidAngel's pages with each title marked against the queue and the NAS.
    What the marks are is engine/test_catalog.py's; this is the route, with nobody asked."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        for p in (mock.patch.object(server, "STATE_DIR", self.d),
                  mock.patch.object(server.catalog.vidangel, "DEFAULT_CACHE", self.d),
                  mock.patch.object(server.catalog, "_get", self.vidangel)):
            p.start()
            self.addCleanup(p.stop)
        soon = mock.patch.object(server.catalog, "gather_soon")
        self.soon = soon.start()
        self.addCleanup(soon.stop)
        self.folders = {"/Media/Movies": [("Drive (2011)", 0, True)], "/MediaVolume2/Movies": [],
                        "/MediaVolume3/Movies": [], "/Media/TV-Shows": [], "/MediaVolume2/TV-Shows": [],
                        "/MediaVolume3/TV-Shows": [],
                        "/Media/Movies/Drive (2011)": [("Drive (2011).mkv", 44, False), ("poster.jpg", 1, False)]}
        self.nas = mock.patch("transfer.connect")
        self.connect = self.nas.start()
        self.addCleanup(self.nas.stop)
        lst = mock.patch("transfer.ftp_listdir_typed", side_effect=lambda ftp, p: self.folders[p])
        lst.start()
        self.addCleanup(lst.stop)

    def vidangel(self, url, key, max_age):
        w = {"id": 1249, "slug": "drive-6bfce", "type": "movie", "title": "Drive", "year": 2011, "tag_count": 85}
        if "work-parameters" in url:
            return {"categories": {"options": [{"slug": "crime", "title": "Crime", "is_genre": True}]},
                    "maturity_ratings": {"options": [{"ids": [17, 18], "title": "R/TV-MA"}]}}
        if "filter-summary" in url:
            return {"tag_set_id": None}
        if "works/1249/" in url:
            return w
        return {"results": [w]}

    def test_each_page_answers_with_its_marks(self):
        page, code = server.catalog_get({"page": "home", "kind": "movie"})
        self.soon.assert_called_once_with()
        self.assertEqual((code, page["rows"][0]["works"][0]["status"]), (200, "here"))
        self.assertIsNone(page["library_error"])
        page, _ = server.catalog_get({"page": "titles", "genre": "crime", "ratings": "17,18"})
        self.assertEqual(page["works"][0]["path"], "/Media/Movies/Drive (2011)")
        with mock.patch.object(server.vidangel, "sitemap_movie_slugs", return_value=[]):
            page, _ = server.catalog_get({"page": "search", "q": "drive"})
        self.assertEqual(len(page["works"]), 1)
        page, _ = server.catalog_get({"page": "title", "kind": "movie", "slug": "drive-6bfce"})
        self.assertEqual([f["path"] for f in page["title"]["files"]], ["/Media/Movies/Drive (2011)/Drive (2011).mkv"])
        page, _ = server.catalog_get({"page": "these", "ids": "1249"})
        self.assertEqual(page["works"][0]["status"], "here")
        self.assertEqual(len(server.catalog_get({"page": "related", "id": "5"})[0]["works"]), 1)
        self.assertEqual(server.catalog_get({"page": "nonsense"})[1], 400)

    def test_a_titles_filters_do_not_wait_for_the_nas(self):
        page, code = server.catalog_get({"page": "filters", "id": "1249"})
        self.assertEqual((code, page["ok"], page["tiles"]), (200, True, []))
        self.connect.assert_not_called()

    def test_the_backup_is_given_his_folders_and_says_how_far_it_is(self):
        films, shows = server._owned()
        self.assertTrue(films and all("key" in e for e in films + shows))
        self.assertIsNone(server.build_state()["backup"])               # nothing keeps in a test
        it = server.vabackup.Backup(os.path.join(server.STATE_DIR, "vidangel-backup"))
        with mock.patch.dict(server._BACKUP, it=it):
            self.assertEqual(server.build_state()["backup"],
                             {"films": 0, "of": None, "shows": 0, "left": None, "looked": None, "refused": None})

    def test_a_film_in_the_queue_is_marked_as_one(self):
        p = "/Media/Movies/Drive (2011)/Drive (2011).mkv"
        with mock.patch.object(server.worklist, "load", return_value=({"items": [{"remote_path": p}]}, None)):
            page, _ = server.catalog_get({"page": "title", "kind": "movie", "slug": "drive-6bfce"})
        self.assertEqual((page["title"]["status"], page["title"]["path"]), ("queued", p))

    def test_a_nas_that_is_asleep_leaves_the_pages_and_says_so(self):
        self.connect.side_effect = OSError("no route to host")
        page, code = server.catalog_get({"page": "home"})
        self.assertEqual((code, page["ok"], page["rows"][0]["works"][0]["status"]), (200, True, None))
        self.assertIn("no route", page["library_error"])

    def test_it_is_on_the_wire_and_behind_the_token(self):
        self.assertIn('self.path.startswith("/api/catalog")', open(server.__file__).read())


class RemoteRoutingTests(unittest.TestCase):
    """Remote access (2026-12-26): the engine mints its own token and must tell the local app which
    addresses lead to it besides loopback, so a phone on another network can pull movies."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(mock.patch.stopall)

    def _token_file(self):
        return os.path.join(self.d, "remote_token")

    def test_the_first_run_writes_a_token_a_restart_never_rotates(self):
        path = self._token_file()
        token = server.ensure_remote_token(path)
        self.assertTrue(token and len(token) >= 16)
        self.assertEqual(server.read_remote_token(path), token)
        self.assertIsNone(server.ensure_remote_token(path))
        self.assertEqual(server.read_remote_token(path), token)

    def test_a_missing_file_reads_as_empty_not_an_error(self):
        self.assertEqual(server.read_remote_token(self._token_file()), "")

    def test_the_state_never_carries_the_token(self):
        """It did until 2026-12-28, for the Mac app to read. A page in a browser is handed the
        state every 1.5 s and has no use for the one password there is."""
        tok = self._token_file()
        token = server.ensure_remote_token(tok)
        mock.patch.object(server, "TOKEN_PATH", tok).start()
        mock.patch.object(server, "MAPS_DIR", self.d).start()
        mock.patch.object(server, "STATE_DIR", self.d).start()
        self.assertNotIn(token, json.dumps(server.build_state()))


class WebPageTests(unittest.TestCase):
    """The page and who gets it, over a real connection. The rules themselves are in test_webfront."""

    ME = {"login": "me@example.com", "name": "box.tail1.ts.net"}
    RELAYED = {"Host": "box.tail1.ts.net", "X-Forwarded-For": "100.1.2.3",
               "Tailscale-User-Login": "me@example.com"}

    def setUp(self):
        import threading
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(server, "read_remote_token", return_value="t" * 32).start()
        self.system = "macOS"
        mock.patch.object(server.why_not, "__defaults__", (lambda: self.ME, lambda _headers: self.system)).start()
        mock.patch.object(server, "state_answer", return_value={"queue": [], "pad": "x" * 4000}).start()
        self.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def _ask(self, path, headers=None, method="GET", body=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        try:
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            return r.status, r.read(), r
        finally:
            c.close()

    def test_the_page_opens_for_its_owner_and_says_nothing_to_anybody_else(self):
        code, body, r = self._ask("/", self.RELAYED)
        self.assertEqual((code, r.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        self.assertIn(b"Expurgate", body)
        self.assertIn("script-src 'self'", r.getheader("Content-Security-Policy"))
        for wrong in ({"Tailscale-User-Login": "you@example.com"}, {"Host": "evil.example"},
                      {"Origin": "https://evil.example"}):
            for path in ("/", "/app.js", "/api/state", "/api/plan?path=x"):
                self.assertEqual(self._ask(path, dict(self.RELAYED, **wrong))[0], 403, (wrong, path))
            self.assertEqual(self._ask("/api/automation", dict(self.RELAYED, **wrong), "POST", "{}")[0], 403)
        no_login = {k: v for k, v in self.RELAYED.items() if k != "Tailscale-User-Login"}
        self.assertEqual(self._ask("/api/state", no_login)[0], 403)
        self.assertEqual(self._ask("/api/state", dict(no_login, **{"X-Expurgate-Token": "t" * 32}))[0], 200)

    def test_a_server_of_the_owners_is_refused_and_told_why(self):
        ours = dict(self.RELAYED, Origin="https://box.tail1.ts.net")
        for self.system, why in (("linux", "runs linux"), ("", "could not say")):
            for path in ("/", "/app.js", "/api/state"):
                code, body, _r = self._ask(path, self.RELAYED)
                self.assertEqual(code, 403, path)
                self.assertIn(why, body.decode())
            code, body, _r = self._ask("/api/gone", ours, "POST", "{}")
            self.assertEqual(code, 403)
            self.assertIn(why, json.loads(body)["error"])
            self.assertEqual(self._ask("/api/state")[0], 200, "this machine's own programs")
            self.assertEqual(self._ask("/api/state", dict(self.RELAYED, **{"X-Expurgate-Token": "t" * 32}))[0], 200)
            stranger = self._ask("/", dict(self.RELAYED, **{"Tailscale-User-Login": "you@example.com"}))
            self.assertEqual(stranger[0], 403)
            self.assertNotIn(why, stranger[1].decode(), "somebody else learns nothing of it")
        self.system = "iOS"
        self.assertEqual(self._ask("/", self.RELAYED)[0], 200)

    def test_a_relayed_request_that_changes_something_says_which_page_it_is_from(self):
        """A browser always says it. A relayed one that does not is no page of ours."""
        self.assertEqual(self._ask("/api/gone", self.RELAYED, "POST", "{}")[0], 403)
        ours = dict(self.RELAYED, Origin="https://box.tail1.ts.net")
        self.assertEqual(self._ask("/api/gone", ours, "POST", "{}")[0], 404)
        self.assertEqual(self._ask("/api/gone", {}, "POST", "{}")[0], 404, "a program of this machine's")

    def test_what_a_request_carries_is_never_taken_for_the_next_request(self):
        """The relay uses one connection to the engine for everybody. What was left unread of a refused
        request was read as the next one, and that one came from this machine: past every rule."""
        import socket
        inner = b"GET /api/state HTTP/1.1\r\nHost: localhost\r\n\r\n"
        size = "Content-Length: %d" % len(inner)
        site = "Origin: https://evil.example"
        for what, first, lines, sent in (
                ("refused", "POST /api/gone", [site, size], inner),
                ("refused, in pieces", "POST /api/gone", [site, "Transfer-Encoding: chunked"], b"0\r\n\r\n" + inner),
                ("let in, in pieces", "POST /api/gone", ["Origin: https://box.tail1.ts.net", "Transfer-Encoding: chunked"],
                 b"\r\n" + inner),
                ("a read that carries something", "GET /gone.js", [size], inner),
                ("no such length", "POST /api/gone", ["Origin: https://box.tail1.ts.net", "Content-Length: x"], inner),
                ("less than nothing", "POST /api/gone", ["Origin: https://box.tail1.ts.net", "Content-Length: -1"], inner),
                ("no such method", "PUT /api/gone", [size], inner)):
            head = [first + " HTTP/1.1"] + ["%s: %s" % kv for kv in self.RELAYED.items()] + lines
            with socket.create_connection(self.srv.server_address, timeout=5) as s:
                s.sendall("\r\n".join(head).encode() + b"\r\n\r\n" + sent)
                got = b""
                try:
                    for piece in iter(lambda: s.recv(65536), b""):
                        got += piece
                except ConnectionResetError:
                    pass                    # closed with something unread on it: that is an end too
                except socket.timeout:
                    self.fail("%s: the connection was left open" % what)
            self.assertLessEqual(got.count(b"HTTP/1."), 1, (what, got[:200]))
            self.assertNotIn(b"xxxx", got, what)
            self.assertNotIn(b" 200 ", got[:20], what)

    def test_a_refused_request_is_told_so_however_much_it_carries(self):
        """A connection closed with something unread on it is cut off, and the answer goes with it."""
        for size in (2, 60000, 3000000):
            for _again in range(5):
                bad = dict(self.RELAYED, Origin="https://evil.example")
                try:
                    code = self._ask("/api/gone", bad, "POST", b"x" * size)[0]
                except (BrokenPipeError, ConnectionResetError):
                    code = 403 if size > 1 << 20 else "cut off"        # a caller that sends without end
                self.assertEqual(code, 403, size)

    def test_this_machines_own_programs_need_nothing(self):
        self.assertEqual(self._ask("/api/state")[0], 200)
        self.assertEqual(self._ask("/api/state", {"Origin": "https://evil.example"})[0], 403)

    def test_a_kept_page_is_sent_again_only_when_it_changed(self):
        tag = self._ask("/")[2].getheader("ETag")
        code, body, _r = self._ask("/", {"If-None-Match": tag})
        self.assertEqual((code, body), (304, b""))
        self.assertEqual(self._ask("/", {"If-None-Match": '"old"'})[0], 200)

    def test_a_long_answer_is_squeezed_for_a_browser(self):
        import gzip
        code, body, r = self._ask("/api/state", {"Accept-Encoding": "gzip, br"})
        self.assertEqual((code, r.getheader("Content-Encoding")), (200, "gzip"))
        self.assertEqual(json.loads(gzip.decompress(body))["queue"], [])
        self.assertIsNone(self._ask("/api/state")[2].getheader("Content-Encoding"))

    def test_what_is_not_there_is_404(self):
        for path in ("/gone.js", "/api/gone", "/../server.py", "/server.py"):
            self.assertEqual(self._ask(path)[0], 404, path)


class TestAsset(unittest.TestCase):
    """The /api/asset route (2026-12-26, the Ally move). Only pure-function tests: the route itself is
    a few lines of do_GET wrapping asset_get, and every refusal the route can make happens there."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self._scratch = server.runners.SCRATCH
        self._state = server.runners.STATE_DIR
        server.runners.SCRATCH = os.path.join(self.d, "scratch")
        server.runners.STATE_DIR = os.path.join(self.d, "state")
        os.makedirs(server.runners.SCRATCH)
        os.makedirs(server.runners.STATE_DIR)

    def tearDown(self):
        server.runners.SCRATCH = self._scratch
        server.runners.STATE_DIR = self._state
        shutil.rmtree(self.d, ignore_errors=True)

    def _put(self, rel, ctype_path=None):
        p = os.path.join(self.d, "scratch", rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(b"x")
        return p

    def test_a_file_under_scratch_is_served_with_its_content_type(self):
        p = self._put("assets/a.jpg")
        real, ctype, code = server.asset_get(p)
        self.assertEqual(code, 200)
        self.assertEqual(ctype, "image/jpeg")
        self.assertEqual(real, os.path.realpath(p))

    def test_an_unknown_extension_is_refused(self):
        """Review 2026-12-27: the route served ANY file under its roots as octet-stream, and one of
        the roots is the state directory. A whitelist of what the app actually fetches (pictures and
        the review proxy) is the only shape that cannot leak a file nobody thought of."""
        p = self._put("assets/a.xyz")
        _, _, code = server.asset_get(p)
        self.assertEqual(code, 403)

    def test_the_state_dir_never_serves_credentials_or_json(self):
        """config.json holds the NAS and Plex credentials and remote_token IS the remote password;
        both sit inside a served root. Neither may ever leave over HTTP, whatever the caller holds."""
        for name in ("config.json", "remote_token", "settings.json", "calibration.json",
                     "naslink.json", "pipelines.json"):
            p = os.path.join(self.d, "state", name)
            with open(p, "w") as fh:
                fh.write("{}")
            payload, _, code = server.asset_get(p)
            self.assertEqual(code, 403, name)
            self.assertNotIn("roots", payload)   # a refusal does not describe the filesystem

    def test_a_picture_in_the_state_dir_is_still_served(self):
        p = os.path.join(self.d, "state", "cast", "a.jpg")
        os.makedirs(os.path.dirname(p))
        with open(p, "wb") as fh:
            fh.write(b"x")
        _, ctype, code = server.asset_get(p)
        self.assertEqual((code, ctype), (200, "image/jpeg"))

    def test_a_symlink_to_a_secret_is_judged_by_where_it_points(self):
        secret = os.path.join(self.d, "state", "config.json")
        with open(secret, "w") as fh:
            fh.write("{}")
        link = os.path.join(self.d, "scratch", "innocent.jpg")
        os.symlink(secret, link)
        _, _, code = server.asset_get(link)
        self.assertEqual(code, 403)

    def test_a_path_that_walks_out_of_the_roots_is_refused(self):
        # realpath kills the ../ walk, and the roots are checked after it, so this cannot escape.
        payload, _, code = server.asset_get(os.path.join(self.d, "scratch", "..", "..", "etc", "passwd"))
        self.assertEqual(code, 403)
        self.assertIn("outside the served roots", payload["error"])
        self.assertNotIn("roots", payload)     # the refusal no longer lists the real directories

    def test_an_absolute_path_outside_the_roots_is_refused(self):
        _, _, code = server.asset_get("/etc/passwd")
        self.assertEqual(code, 403)

    def test_a_missing_file_is_a_404_and_an_empty_path_a_400(self):
        _, _, code = server.asset_get(os.path.join(server.runners.SCRATCH, "nope.jpg"))
        self.assertEqual(code, 404)
        _, _, code = server.asset_get("")
        self.assertEqual(code, 400)
        _, _, code = server.asset_get(None)
        self.assertEqual(code, 400)

    def test_a_directory_is_not_a_file(self):
        _, _, code = server.asset_get(server.runners.SCRATCH)
        self.assertIn(code, (403, 404))      # never served; it has no picture extension either


class RemoteAuthTests(unittest.TestCase):
    """Who may call the engine from another machine (review 2026-12-27). The handler's check was
    untestable where it lived and did more than its comment said: `?token=` opened EVERY route, so
    the remote password travelled in the URL of ordinary API calls, and it was compared with `==`."""

    TOKEN = "a" * 32

    def test_loopback_is_trusted_without_a_token(self):
        for ip in ("127.0.0.1", "::1"):
            self.assertTrue(server.authorized(ip, None, "GET", "/api/state", ""))

    def test_a_remote_caller_needs_the_header_token(self):
        self.assertTrue(server.authorized("100.1.2.3", self.TOKEN, "GET", "/api/state", self.TOKEN))
        self.assertTrue(server.authorized("100.1.2.3", self.TOKEN, "POST", "/api/queue", self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", "b" * 32, "GET", "/api/state", self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", None, "GET", "/api/state", self.TOKEN))

    def test_no_token_on_disk_means_no_remote_access_at_all(self):
        self.assertFalse(server.authorized("100.1.2.3", "", "GET", "/api/state", ""))
        self.assertFalse(server.authorized("100.1.2.3", None, "GET", "/api/asset?token=", ""))

    def test_the_query_token_opens_only_the_two_media_routes(self):
        q = "?path=/x.mp4&token=" + self.TOKEN
        self.assertTrue(server.authorized("100.1.2.3", None, "GET", "/api/movie" + q, self.TOKEN))
        self.assertTrue(server.authorized("100.1.2.3", None, "GET", "/api/asset" + q, self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", None, "GET", "/api/state" + q, self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", None, "GET", "/api/settings" + q, self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", None, "POST", "/api/movie" + q, self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", None, "GET",
                                           "/api/movie?token=" + "b" * 32, self.TOKEN))

    def test_the_token_file_is_private_and_an_old_loose_one_is_tightened(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "remote_token")
            server.ensure_remote_token(p)
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            os.chmod(p, 0o644)                       # what every engine before this fix wrote
            before = server.read_remote_token(p)
            self.assertIsNone(server.ensure_remote_token(p))
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            self.assertEqual(server.read_remote_token(p), before)   # tightened, never rotated
        finally:
            shutil.rmtree(d, ignore_errors=True)


class RangeTests(unittest.TestCase):
    """One Range parser for both media routes (review 2026-12-27). AVPlayer will not play a file
    over HTTP from a server that ignores Range, and /api/asset ignored it."""

    def test_no_header_is_the_whole_file(self):
        self.assertEqual(server.parse_range(None, 100), (0, 99, 200))
        self.assertEqual(server.parse_range("", 100), (0, 99, 200))

    def test_the_three_forms(self):
        self.assertEqual(server.parse_range("bytes=10-19", 100), (10, 19, 206))
        self.assertEqual(server.parse_range("bytes=90-", 100), (90, 99, 206))
        self.assertEqual(server.parse_range("bytes=-10", 100), (90, 99, 206))

    def test_an_end_past_the_file_is_clamped(self):
        self.assertEqual(server.parse_range("bytes=50-5000", 100), (50, 99, 206))

    def test_a_start_past_the_file_is_unsatisfiable(self):
        self.assertEqual(server.parse_range("bytes=100-", 100), (0, 0, 416))
        self.assertEqual(server.parse_range("bytes=30-20", 100), (0, 0, 416))

    def test_garbage_falls_back_to_the_whole_file(self):
        for h in ("bytes=a-b", "items=0-5", "bytes=", "bytes=-", "bytes=-0"):
            self.assertEqual(server.parse_range(h, 100)[2] in (200, 416), True, h)
        self.assertEqual(server.parse_range("bytes=a-b", 100), (0, 99, 200))

    def test_an_empty_file_never_divides_or_goes_negative(self):
        self.assertEqual(server.parse_range(None, 0), (0, -1, 200))
        self.assertEqual(server.parse_range("bytes=0-", 0), (0, 0, 416))


class AiPauseStatusTests(unittest.TestCase):
    """The engine published `ai_paused` and nothing read it (review 2026-12-27): a scan frozen for
    a chat showed "Scanning ..." with a bar that never moved."""

    def test_a_frozen_pass_says_it_is_paused_and_why(self):
        line = server.status_line({"running": True, "enabled": True, "ai_paused": True,
                                   "current": ["pass1", "/Media/a.mkv"]},
                                  [{"remote_path": "/Media/a.mkv", "title": "A"}])
        self.assertIn("Paused", line)
        self.assertIn("AI", line)
        self.assertNotIn("Preparing", line)

    def test_paused_with_nothing_running_still_says_so(self):
        line = server.status_line({"running": True, "enabled": True, "ai_paused": True,
                                   "waiting": 2}, [])
        self.assertIn("Paused", line)

    def test_off_wins_over_paused(self):
        line = server.status_line({"running": False, "ai_paused": True, "waiting": 0}, [])
        self.assertTrue(line.startswith("Off"))


class DecideFirstTests(_Maps):
    """Decided 2026-12-27: every choice is made first, and then the processing runs to the finished file
    without a question. VidAngel's list needs only the title and year in the path, so the choices are
    offered, stored and counted before a film is downloaded."""

    PATH = "/MediaVolume3/Movies/A Film (2001)/A Film (2001).mkv"
    TAGS = [
        {"tag_id": 1, "leaf_id": 61, "leaf": "", "root": "Profanity", "mapped_to": "language",
         "start": 600, "end": 600},
        {"tag_id": 2, "leaf_id": 62, "leaf": "", "root": "Profanity", "mapped_to": "language",
         "start": 700, "end": 700},                              # hell: PG keeps it
        {"tag_id": 3, "leaf_id": 46, "leaf": "", "root": "Sex", "mapped_to": "nudity",
         "start": 900, "end": 912},
    ]

    def _queue(self, **fields):
        wl = worklist.new_list()
        worklist.add(wl, self.PATH, "PG")
        wl["items"][0].update(fields)
        worklist.save(wl, worklist.list_path(self.d))

    def _item(self):
        wl, _why = worklist.load(worklist.list_path(self.d))
        return wl["items"][0]

    def _carried(self, path, runtime):
        self.asked = getattr(self, "asked", []) + [(path, runtime)]
        return {"tags": self.TAGS}, {"title": "A Film", "year": 2001, "reason": None}

    @staticmethod
    def _unknown(path, runtime):
        return None, {"title": "A Film", "year": 2001, "reason": "no VidAngel match"}

    def test_a_title_vidangel_has_but_not_for_this_file_says_so_until_it_has(self):
        self._queue()
        both = "this file holds more than one episode"
        self.assertEqual(server.resolve_decide(self.PATH, fetch=lambda p, r: (
            None, {"title": "A Film", "year": 2001, "reason": both, "refused": both})), "none")
        row = server.build_state()["queue"][0]
        self.assertEqual((row["unavailable"], row["refused"]), (True, both))
        server.resolve_decide(self.PATH, fetch=self._unknown)
        self.assertIsNone(server.build_state()["queue"][0]["refused"])
        self.assertEqual(server.resolve_decide(self.PATH, fetch=self._carried), "needed")

    def test_the_choices_are_offered_before_the_film_is_downloaded(self):
        self._queue()
        view = server.plan_view(self.PATH, fetch=self._carried)
        self.assertEqual(self.asked, [(self.PATH, None)], "title and year only: no file, no runtime")
        self.assertTrue(view["matched"] and view["queued"])
        by = {g["key"]: g for g in view["groups"]}
        self.assertEqual((by["word:fuck"]["choice"], by["word:fuck"]["actions"]),
                         ("mute", ["mute", "keep"]))
        self.assertEqual((by["scene:Sex"]["choice"], by["scene:Sex"]["actions"]),
                         ("filter", ["filter", "keep"]))
        # A word the tier keeps is a switch that starts off, not a locked row (2026-12-27).
        self.assertFalse(by["word:hell"]["locked"])
        self.assertEqual(by["word:hell"]["choice"], "keep")
        # Every single entry is there to switch on its own, carrying its kind's setting.
        self.assertEqual([(t["id"], t["choice"]) for t in by["word:fuck"]["tags"]], [("1", "mute")])
        self.assertEqual(by["scene:Sex"]["section"], "Sex & Nudity")

    def test_a_stored_choice_is_what_the_row_shows_down_to_a_single_entry(self):
        self._queue(plan={"groups": {"word:fuck": "keep", "word:hell": "mute"},
                          "tags": {"3": "keep", "1": "nonsense"}})
        by = {g["key"]: g for g in server.plan_view(self.PATH, fetch=self._carried)["groups"]}
        self.assertEqual(by["word:fuck"]["choice"], "keep")
        self.assertEqual(by["word:hell"]["choice"], "mute", "a word the tier keeps can be switched on")
        self.assertEqual(by["scene:Sex"]["default"], "filter")
        self.assertEqual(by["scene:Sex"]["tags"][0]["choice"], "keep", "its own switch wins")
        self.assertEqual(by["scene:Sex"]["choice"], "keep", "and nothing else of the row is on")
        self.assertEqual(by["word:fuck"]["tags"][0]["choice"], "keep", "garbage falls back to its kind")

    def test_the_title_facts_come_from_vidangels_own_record_and_only_a_few(self):
        def carried(path, runtime):
            return ({"tags": self.TAGS,
                     "work": {"title": "A Film", "year": 2001, "mpaa_rating": "R", "runtime": 6000,
                              "description": "Two people talk.", "id": 9, "purchase_only": False,
                              "tagline": "They talk.",
                              "poster_url": "https://example.invalid/p.jpg",
                              "backdrop_url": "http://example.invalid/b.jpg",
                              "offering_groups": [{"x": 1}]}},
                    {"title": "A Film", "year": 2001, "reason": None})
        self._queue()
        work = server.plan_view(self.PATH, fetch=carried)["work"]
        self.assertEqual(work, {"title": "A Film", "year": 2001, "rating": "R", "runtime": 6000,
                                "description": "Two people talk.", "tagline": "They talk.",
                                "poster_url": "https://example.invalid/p.jpg"})
        self.assertIsNone(server.plan_view(self.PATH, fetch=self._carried)["work"])

    def test_a_title_with_no_list_is_marked_unavailable_and_not_counted_as_waiting(self):
        self._queue(decide="none")
        st = server.build_state()
        row = st["queue"][0]
        self.assertTrue(row["unavailable"])
        self.assertFalse(row["needs_decision"])
        self.assertEqual((st["automation"]["waiting"], st["automation"]["undecided"]), (0, 0))

    def test_a_title_vidangel_does_not_carry_has_nothing_to_choose(self):
        self._queue()
        view = server.plan_view(self.PATH, fetch=self._unknown)
        self.assertEqual((view["matched"], view["groups"], view["reason"]),
                         (False, [], "no VidAngel match"))

    def test_the_lookup_decides_whether_the_film_waits(self):
        self._queue(decide="checking")
        self.assertEqual(server.resolve_decide(self.PATH, fetch=self._carried), "needed")
        self.assertEqual(self._item()["decide"], "needed")
        self.assertEqual(server.resolve_decide(self.PATH, fetch=self._unknown), "none")
        self.assertEqual(self._item()["decide"], "none")

    # NO ANSWER IS NOT "NO" (2026-12-28). A lookup that failed used to be recorded as "none": the
    # page said "VidAngel has no filters for this title" and Start was refused, for a film
    # VidAngel has, until somebody happened to open its page again. That was written when a film
    # without a list was scanned in full and reviewed; since Start came, "none" is a dead end.

    @staticmethod
    def _down(path, runtime):
        return None, {"title": "A Film", "year": 2001,
                      "reason": "VidAngel could not be reached (OSError: no route to host)"}

    @staticmethod
    def _boom(path, runtime):
        raise RuntimeError("an answer nobody expected")

    def test_a_lookup_nobody_answered_is_not_a_no(self):
        for fetch in (self._down, self._boom):
            self._queue(decide="checking")
            self.assertEqual(server.resolve_decide(self.PATH, fetch=fetch), "checking")
            self.assertEqual(self._item()["decide"], "checking")
            row = server.build_state()["queue"][0]
            self.assertTrue(row["unreached"], "the page can say why it is still asking")
            self.assertFalse(row["unavailable"])
            # And the answer, when it comes, clears it.
            self.assertEqual(server.resolve_decide(self.PATH, fetch=self._carried), "needed")
            row = server.build_state()["queue"][0]
            self.assertEqual((row["decide"], row["unreached"]), ("needed", False))

    def test_an_answer_already_given_is_not_lost_to_a_lookup_nobody_answered(self):
        for had in ("needed", "none"):
            self._queue(decide=had)
            self.assertEqual(server.resolve_decide(self.PATH, fetch=self._down), had)
            self.assertEqual(self._item()["decide"], had)

    def test_the_film_page_is_told_that_vidangel_did_not_answer(self):
        self._queue(decide="checking")
        self.assertTrue(server.plan_view(self.PATH, fetch=self._down)["unreachable"])
        self.assertFalse(server.plan_view(self.PATH, fetch=self._unknown)["unreachable"])
        self.assertFalse(server.plan_view(self.PATH, fetch=self._carried)["unreachable"])

    def test_it_is_asked_again_until_somebody_answers_and_less_and_less_often(self):
        self._queue(decide="checking")
        answers, naps = [self._down] * 9 + [self._carried], []
        got = server.ask_until_answered(self.PATH, sleep=naps.append,
                                        fetch=lambda p, r: answers.pop(0)(p, r))
        self.assertEqual(got, "needed")
        self.assertEqual(len(naps), 9)
        self.assertEqual(naps, sorted(naps))
        self.assertLessEqual(naps[0], 10)
        self.assertLessEqual(naps[-1], 1800)

    def test_the_asking_ends_with_the_film_or_with_an_answer_from_elsewhere(self):
        def gone(_s):
            worklist.save(worklist.new_list(), worklist.list_path(self.d))
        self._queue(decide="checking")
        self.assertIsNone(server.ask_until_answered(self.PATH, fetch=self._down, sleep=gone))
        # The film's page was opened meanwhile, and that lookup was answered.
        self._queue(decide="checking")
        asked = []

        def down(path, runtime):
            asked.append(path)
            return self._down(path, runtime)
        self.assertEqual(server.ask_until_answered(self.PATH, fetch=down,
                                                   sleep=lambda _s: self._queue(decide="needed")),
                         "needed")
        self.assertEqual(len(asked), 1)

    def test_a_film_is_asked_about_by_one_thread_at_a_time(self):
        import threading
        self._queue(decide="checking")
        server.DECIDE_LOOKUPS["on"] = True
        self.addCleanup(server.DECIDE_LOOKUPS.__setitem__, "on", False)
        hold, calls = threading.Event(), []

        def slow(path, **_k):
            calls.append(path)
            hold.wait(5)
        with mock.patch.object(server, "ask_until_answered", slow):
            first = server.resolve_decide_async(self.PATH)
            self.assertIsNone(server.resolve_decide_async(self.PATH), "already being asked")
            hold.set()
            first.join(5)
            again = server.resolve_decide_async(self.PATH)
            self.assertIsNotNone(again)
            again.join(5)
        self.assertEqual(calls, [self.PATH, self.PATH])

    def test_importing_the_server_never_starts_a_lookup(self):
        """Only the real server (main) switches lookups on: a test or a tool adding a film must
        not reach the network or leave the film at "checking"."""
        self.assertFalse(server.DECIDE_LOOKUPS["on"])
        self.assertIsNone(server.resolve_decide_async(self.PATH))

    def test_saving_the_choices_normalises_them_and_releases_the_film(self):
        self._queue(decide="needed")
        ok, why = server.save_plan(self.PATH, {"groups": {"word:fuck": "keep", "x": "explode"},
                                               "junk": 1})
        self.assertTrue(ok, why)
        item = self._item()
        self.assertEqual(item["plan"], {"groups": {"word:fuck": "keep"}, "tags": {}, "rule": server.plan_mod.RULE})
        self.assertFalse(worklist.needs_decision(item))

    def test_saving_is_refused_for_garbage_and_for_a_film_that_is_not_queued(self):
        self._queue(decide="needed")
        self.assertEqual(server.save_plan(self.PATH, "mute it all"), (False, "not a set of choices"))
        self.assertEqual(server.save_plan("/Media/other.mkv", {}), (False, "not queued"))
        self.assertIsNone(self._item()["plan"])

    def test_changing_the_choices_after_a_scan_runs_the_scan_again_with_them(self):
        """Cheap: every finished step is reused, and only the join and the decisions are redone."""
        for state in ("awaiting_review", "ready_for_pass_2"):
            self.sm["state"] = state
            segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
            self._queue(decide="needed", fingerprint="fp1")
            ok, why = server.save_plan(self.PATH, {"groups": {}})
            self.assertTrue(ok, why)
            sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
            self.assertEqual(sm["state"], "pass1_queued", state)

    def test_a_film_already_rendering_or_finished_keeps_the_choices_it_was_made_with(self):
        for state in ("ready_for_pass_2", "pass2_queued", "pass2_running", "done"):
            self.sm["state"] = state
            segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
            self._queue(decide="needed", fingerprint="fp1")
            with self._working_on(self.PATH, "pass2"):
                ok, why = server.save_plan(self.PATH, {"groups": {}})
            self.assertFalse(ok, state)
            self.assertIn("already", why)
            self.assertIsNone(self._item()["plan"])

    def _working_on(self, path, kind):
        sup = mock.Mock(current=(kind, path))
        sup.pipeline_for.return_value = None
        return mock.patch.dict(server._SUP, {"supervisor": sup})

    def _paused(self, state, plan, tier="PG", **sm):
        self.sm.update(dict(sm, state=state, tier="PG"))
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
        self._queue(decide="needed", fingerprint="fp1", plan=plan, tier=tier)

    def _state(self):
        return segmap.load(segmap.map_path(self.d, "fp1"))[0]["state"]

    def test_continue_carries_a_paused_film_on_where_it_was(self):
        """Found 2026-12-28: Deactivate in the middle of a render, then Continue on the film's
        page: "this film is already pass2 running". Decided: a film that was stopped goes on where it
        stopped, not at the beginning of the step."""
        plan = {"groups": {"word:fuck": "keep"}, "tags": {}, "rule": server.plan_mod.RULE}
        for state in ("pass2_running", "pass2_queued", "ready_for_pass_2"):
            self._paused(state, plan)
            armed = []
            ok, why = server.start_film(self.PATH, plan, arm=lambda: armed.append(1))
            self.assertTrue(ok, why)
            self.assertEqual(armed, [1])
            self.assertIn(self._state(), ("pass2_queued", "ready_for_pass_2"), state)

    def test_so_does_a_level_that_filters_other_things_since(self):
        """Its cards were decided by the old rule, and the page shows the new one."""
        old = {"groups": {"word:fuck": "keep"}, "tags": {}}
        self._paused("pass2_queued", old)
        self.assertTrue(server.start_film(self.PATH, dict(old, rule=server.plan_mod.RULE), arm=lambda: None)[0])
        self.assertEqual(self._state(), "pass1_queued")

    def test_other_switches_send_a_paused_film_through_its_scan_again(self):
        for state in ("pass2_running", "pass2_queued", "pass1_running"):
            self._paused(state, {"groups": {}, "tags": {}})
            ok, why = server.start_film(self.PATH, {"groups": {"word:fuck": "keep"}},
                                        arm=lambda: None)
            self.assertTrue(ok, why)
            self.assertEqual(self._state(), "pass1_queued", state)

    def test_so_does_another_level(self):
        """The level menu re-tiers the finished scan's map (_retier_map), which cannot add a word
        the first level never looked for: the same switches at another level is another scan."""
        self._paused("pass2_queued", {"groups": {}, "tags": {}}, tier="G")
        server._retier_map("fp1", "G")
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, arm=lambda: None)[0])
        self.assertEqual(self._state(), "pass1_queued")

    def test_start_saves_the_filters_and_switches_the_pipeline_on(self):
        """One press, both halves: Start starts the processing (server.start_film)."""
        self._queue(decide="needed")
        armed = []
        ok, why = server.start_film(self.PATH, {"groups": {"word:fuck": "keep"},
                                                "tags": {"3": "keep"}},
                                    arm=lambda: armed.append(1))
        self.assertTrue(ok, why)
        self.assertEqual(self._item()["plan"], {"groups": {"word:fuck": "keep"}, "tags": {"3": "keep"}, "rule": server.plan_mod.RULE})
        self.assertEqual(armed, [1])

    def test_a_refused_start_switches_nothing_on(self):
        armed = []
        for decide, said in (("none", "no filters for this title"), ("checking", "still looking")):
            self._queue(decide=decide)
            ok, why = server.start_film(self.PATH, {"groups": {}}, arm=lambda: armed.append(1))
            self.assertFalse(ok)
            self.assertIn(said, why)
            self.assertIsNone(self._item()["plan"])
        self._queue(decide="needed")
        self.assertFalse(server.start_film(self.PATH, "everything", arm=lambda: armed.append(1))[0])
        self.assertEqual(armed, [])

    def test_start_puts_a_failed_film_back_in_line(self):
        # Failed before a map existed: the failure is the queue record's own.
        self._queue(decide="needed", failed=True, note="download failed")
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, arm=lambda: None)[0])
        self.assertNotIn("failed", self._item())
        self.assertNotIn("note", self._item())
        # Failed with a map: the map goes back to the start of the scan.
        self.sm["state"] = "failed"
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
        self._queue(decide="needed", fingerprint="fp1")
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, arm=lambda: None)[0])
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["state"], "pass1_queued")
        # Saving filters alone does not restart a failed film: only Start does.
        self.sm["state"] = "failed"
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
        self.assertTrue(server.save_plan(self.PATH, {"groups": {}})[0])
        sm, _ = segmap.load(segmap.map_path(self.d, "fp1"))
        self.assertEqual(sm["state"], "failed")

    def _step_record(self, failed=True):
        rec = server.progress.new()
        server.progress.begin(rec, "download", 1.0)
        if failed:
            server.progress.fail(rec, "download", "download failed 3 times: gone", 2.0)
        with open(os.path.join(self.d, "pipelines.json"), "w") as f:
            json.dump({self.PATH: rec}, f)
        server._PIPES["mtime"] = None

    def test_a_film_started_again_does_not_go_on_reading_as_failed(self):
        """The step record of the run that failed was kept until the film's own turn came, so a
        film started again behind another one still said "failed", with a Start button."""
        self._queue(decide="needed", failed=True, note="download failed")
        self._step_record()
        self.assertEqual(server.build_state()["queue"][0]["pipeline"]["error"]["message"],
                         "download failed 3 times: gone")
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, arm=lambda: None)[0])
        self.assertIsNone(server.build_state()["queue"][0]["pipeline"].get("error"))

    def test_saving_filters_alone_keeps_the_record_of_the_failure(self):
        self._queue(decide="needed", failed=True)
        self._step_record()
        self.assertTrue(server.save_plan(self.PATH, {"groups": {}})[0])
        self.assertTrue(server.build_state()["queue"][0]["pipeline"]["error"])

    def test_start_gives_a_film_that_was_set_aside_its_turn_back(self):
        """A film set aside (no room on the disk, three failed downloads) was only ever let back
        in by switching the whole pipeline off and on. Start on its own page, pressed while
        another film was being made, said "started" and did nothing."""
        self._queue(decide="needed", plan={"groups": {}, "tags": {}})
        self._step_record()
        sup = server.runners.Supervisor(state_dir=self.d, scratch=self.d)
        sup._parked = {self.PATH: "not enough room", "/Media/other.mkv": "not enough room"}
        was = server._SUP["supervisor"]
        self.addCleanup(server._SUP.__setitem__, "supervisor", was)
        server._SUP["supervisor"] = sup
        st = server.build_state()
        self.assertEqual(st["automation"]["waiting"], 0, "Activate is not about to start it")
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, arm=lambda: None)[0])
        self.assertEqual(list(sup.parked()), ["/Media/other.mkv"])
        st = server.build_state()
        self.assertIsNone(st["queue"][0]["pipeline"].get("error"))
        self.assertEqual(st["automation"]["waiting"], 1)

    def test_a_second_press_on_start_leaves_a_running_films_steps_alone(self):
        self._queue(decide="needed", plan={"groups": {}, "tags": {}})
        self._step_record(failed=False)
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, arm=lambda: None)[0])
        self.assertIn(self.PATH, server._persisted_pipelines())

    # ANOTHER EDITION OF A FINISHED FILM (2026-12-28; user: "the experience of expurgate should
    # mirror the experience in vidangel"). On VidAngel a title's filters can be changed and the
    # film played again as often as you like. Here a finished film's page was locked, and a
    # second level of the same film (G after PG) meant Remove, add, wait for the lookup, Start.

    def _finished(self, **fields):
        self.sm["state"] = "done"
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
        self._queue(decide="needed", fingerprint="fp1",
                    plan={"groups": {"word:fuck": "mute"}, "tags": {}}, **fields)

    def test_start_on_a_finished_film_makes_another_edition(self):
        self._finished()
        armed = []
        ok, why = server.start_film(self.PATH, {"groups": {"word:fuck": "keep", "word:hell": "mute"}},
                                    tier="G", arm=lambda: armed.append(1))
        self.assertTrue(ok, why)
        item = self._item()
        self.assertEqual(item["tier"], "G")
        self.assertEqual(item["plan"]["groups"], {"word:fuck": "keep"}, "G mutes the other by itself: he did not switch it")
        # The finished edition's record is put away whole, never destroyed, exactly as Remove
        # does it, and the film is in line as one that has not been scanned.
        self.assertFalse(os.path.exists(segmap.map_path(self.d, "fp1")))
        kept = os.path.join(self.d, server.ARCHIVE_DIRNAME, os.path.basename(segmap.map_path(self.d, "fp1")))
        self.assertEqual(segmap.load(kept)[0]["state"], "done")
        row = server.build_state()["queue"][0]
        self.assertEqual((row["state"], row["tier"]), ("unscanned", "G"))
        self.assertEqual(armed, [1])

    def test_another_edition_at_the_same_level_needs_no_level(self):
        self._finished()
        self.assertTrue(server.start_film(self.PATH, {"groups": {"word:fuck": "keep"}},
                                          arm=lambda: None)[0])
        self.assertEqual(self._item()["tier"], "PG")
        self.assertEqual(server.build_state()["queue"][0]["state"], "unscanned")

    def test_a_level_nobody_offers_starts_nothing_and_puts_nothing_away(self):
        self._finished()
        armed = []
        ok, why = server.start_film(self.PATH, {"groups": {}}, tier="R", arm=lambda: armed.append(1))
        self.assertFalse(ok)
        self.assertIn("tier", why)
        self.assertTrue(os.path.exists(segmap.map_path(self.d, "fp1")))
        self.assertEqual(self._item()["plan"], {"groups": {"word:fuck": "mute"}, "tags": {}})
        self.assertEqual(armed, [])

    def test_a_film_being_rendered_is_never_started_again(self):
        self.sm["state"] = "pass2_running"
        segmap.save(self.sm, segmap.map_path(self.d, "fp1"))
        self._queue(decide="needed", fingerprint="fp1")
        with self._working_on(self.PATH, "pass2"):
            ok, why = server.start_film(self.PATH, {"groups": {}}, tier="G", arm=lambda: None)
        self.assertFalse(ok)
        self.assertIn("already", why)
        self.assertEqual(self._item()["tier"], "PG")

    def _remove_over_http(self, cancelled):
        """(the queue as it is on disk when the pass is stopped, was the NAS cleared up)."""
        import http.client
        import threading
        self._queue(decide="needed", fingerprint="fp1")
        seen, cleared = [], threading.Event()

        def stop(*_a):
            seen.append(worklist.load(worklist.list_path(self.d))[0]["items"])
            return cancelled, "stopped"
        sup = mock.Mock(current=None)
        sup.pipeline_for.return_value = None
        sup.clear_stages.side_effect = cleared.set
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with mock.patch.dict(server._SUP, {"supervisor": sup}), \
                mock.patch.object(server, "cancel_in_flight", stop), \
                mock.patch.object(server, "_worklist_view", return_value={}), \
                mock.patch.object(server.Handler, "log_message", lambda *_a: None):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("POST", "/api/queue", json.dumps({"action": "remove", "fingerprint": "fp1",
                                                        "remote_path": self.PATH}),
                      {"Content-Type": "application/json"})
            self.assertEqual(c.getresponse().status, 200)
            c.close()
            cleared.wait(0.2 if cancelled else 5)
        return seen, cleared.is_set()

    def test_a_removed_film_is_off_the_queue_before_its_pass_is_stopped(self):
        """The pass asks the queue whether it was paused or removed: told "paused", it keeps the
        source and the part-sent edition of a film nobody has any more."""
        self.assertEqual(self._remove_over_http(cancelled=True), ([[]], False))

    def test_removing_a_paused_film_clears_what_it_had_sent(self):
        self.assertEqual(self._remove_over_http(cancelled=False), ([[]], True))

    def test_saving_filters_alone_never_restarts_a_finished_film(self):
        self._finished()
        ok, why = server.save_plan(self.PATH, {"groups": {}})
        self.assertFalse(ok)
        self.assertIn("already", why)
        self.assertTrue(os.path.exists(segmap.map_path(self.d, "fp1")))

    def test_a_level_from_a_page_that_is_behind_changes_nothing(self):
        """The phone pressed Start; the computer's page has not heard of it and its menu is moved."""
        self._queue(decide="needed", plan={"groups": {}})
        wl, _why = worklist.load(worklist.list_path(self.d))
        with mock.patch.dict(server._SUP, {"supervisor": mock.Mock(current=("pass1", self.PATH))}):
            ok, why = server.set_level(wl, self.PATH, "G")
        self.assertEqual((ok, why), (False, "this film is already being made"))
        self.assertTrue(server.set_level(wl, self.PATH, "PG-13")[0])
        self.assertEqual(wl["items"][0]["tier"], "PG-13")
        self._finished()
        wl, _why = worklist.load(worklist.list_path(self.d))
        ok, why = server.set_level(wl, self.PATH, "G")
        self.assertEqual((ok, wl["items"][0]["tier"]), (False, "PG"))
        self.assertIn("already done", why)
        self.assertEqual(segmap.load(segmap.map_path(self.d, "fp1"))[0]["tier"], "PG")

    def test_a_level_sent_with_start_is_for_another_edition_only(self):
        """Before the first Start the level is the queue's own (the page's menu sets it at
        once); a film that failed is started again as it was."""
        self._queue(decide="needed")
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, tier="G", arm=lambda: None)[0])
        self.assertEqual(self._item()["tier"], "PG")

    def test_the_page_can_ask_where_another_level_starts_the_switches(self):
        """The finished film's page offers the level again. Its switches must then show where
        THAT level starts them; what he switched himself stays switched (2026-12-29)."""
        self._finished()
        wl, _why = worklist.load(worklist.list_path(self.d))
        wl["items"][0]["plan"] = {"groups": {"word:hell": "keep", "word:fuck": "keep"}, "tags": {}}
        worklist.save(wl, worklist.list_path(self.d))
        made = {g["key"]: g["choice"] for g in server.plan_view(self.PATH, fetch=self._carried)["groups"]}
        self.assertEqual((made["word:hell"], made["word:fuck"]), ("keep", "keep"))
        view = server.plan_view(self.PATH, fetch=self._carried, tier="G")
        at_g = {g["key"]: g for g in view["groups"]}
        self.assertEqual(view["tier"], "G")
        self.assertEqual((at_g["word:hell"]["choice"], at_g["word:fuck"]["choice"]), ("mute", "keep"))
        self.assertEqual((view["plan"]["groups"], view["rule"]), ({"word:fuck": "keep"}, server.plan_mod.RULE))
        self.assertFalse(view["as_made"], "saved before each entry had a start of its own")
        wl["items"][0]["plan"]["rule"] = server.plan_mod.RULE
        worklist.save(wl, worklist.list_path(self.d))
        self.assertTrue(server.plan_view(self.PATH, fetch=self._carried)["as_made"])
        self.assertEqual([t["choice"] for t in at_g["word:hell"]["tags"]], ["mute"])
        # Asking changes nothing the engine holds.
        self.assertEqual(self._item()["tier"], "PG")
        self.assertEqual(self._item()["plan"]["groups"]["word:hell"], "keep")
        # A level nobody offers is answered as the film's own.
        self.assertEqual(server.plan_view(self.PATH, fetch=self._carried, tier="R")["tier"], "PG")

    def test_the_state_says_which_film_is_waiting_for_choices(self):
        self._queue(decide="needed")
        st = server.build_state()
        row = [r for r in st["queue"] if r.get("remote_path") == self.PATH][0]
        self.assertTrue(row["needs_decision"])
        self.assertEqual((row["decide"], row["plan"]), ("needed", None))
        step = [s for s in row["pipeline"]["steps"] if s["key"] == "decide"][0]
        self.assertEqual(step["status"], "running")
        self.assertIn("press Start", step["detail"])
        # Not "queued" in the sense Activate means: Activate will not start it.
        self.assertEqual((st["automation"]["waiting"], st["automation"]["undecided"]), (0, 1))
        self.assertIn("1 film is waiting for you to press Start", st["status_line"])

    def test_once_chosen_it_is_ordinary_queued_work(self):
        self._queue(decide="needed", plan={"groups": {}, "tags": {}})
        st = server.build_state()
        row = [r for r in st["queue"] if r.get("remote_path") == self.PATH][0]
        self.assertFalse(row["needs_decision"])
        self.assertEqual((st["automation"]["waiting"], st["automation"]["undecided"]), (1, 0))
        step = [s for s in row["pipeline"]["steps"] if s["key"] == "decide"][0]
        self.assertEqual((step["status"], step["detail"]), ("done", "every default kept"))


    def test_a_film_queued_before_the_choices_existed_is_asked_at_start(self):
        """Live 2026-12-27: Pulp Fiction was scanned the day before the choices existed, so its
        queue record had never been asked and its list could not be reached. At start every
        such film is asked, and held ("checking") while it is."""
        self._queue()                                   # decide: None, no plan
        self.assertEqual(server.recheck_decides(), [], "off outside the real server: asks nothing")
        self.assertIsNone(self._item().get("decide"))
        server.DECIDE_LOOKUPS["on"] = True
        self.addCleanup(server.DECIDE_LOOKUPS.__setitem__, "on", False)
        with mock.patch.object(server, "resolve_decide_async") as later:
            self.assertEqual(server.recheck_decides(), [self.PATH])
        later.assert_called_once_with(self.PATH)
        self.assertEqual(self._item()["decide"], "checking")
        # "No filters" is asked again at every start: VidAngel adds titles, and before
        # 2026-12-28 a lookup that failed was recorded as a no. It stays a no while it is asked.
        self._queue(decide="none")
        with mock.patch.object(server, "resolve_decide_async") as later:
            self.assertEqual(server.recheck_decides(), [self.PATH])
        later.assert_called_once_with(self.PATH)
        self.assertEqual(self._item()["decide"], "none")
        # A film that already has its choices, or a list to choose from, is not.
        self._queue(decide="needed")
        with mock.patch.object(server, "resolve_decide_async") as later:
            self.assertEqual(server.recheck_decides(), [])
        self._queue(plan={"groups": {}, "tags": {}})
        with mock.patch.object(server, "resolve_decide_async") as later:
            self.assertEqual(server.recheck_decides(), [])

    def test_a_film_vidangel_said_no_to_is_asked_about_while_the_engine_runs(self):
        """The engine on the Ally runs for weeks, and only its start asked again. The page says
        "asks VidAngel again every day", so the round has to come well inside the day a kept
        "no" stands for."""
        self.assertLess(server.ASK_NOES_EVERY_S, server.vidangel.NO_STANDS_S / 4)
        self._queue(decide="none")
        self.assertEqual(server.ask_the_noes(fetch=self._unknown), {self.PATH: "none"})
        self.assertEqual(server.ask_the_noes(fetch=self._down), {self.PATH: "none"}, "no answer is no news")
        self.assertFalse(self._item().get("unreached"))
        self.assertEqual(server.ask_the_noes(fetch=self._carried), {self.PATH: "needed"})
        self.assertEqual(self._item()["decide"], "needed", "it waits for its filters like any other")
        asked = []
        self.assertEqual(server.ask_the_noes(fetch=lambda *a: asked.append(a)), {})
        self._queue(decide="none", plan={"groups": {}, "tags": {}})
        self.assertEqual(server.ask_the_noes(fetch=lambda *a: asked.append(a)), {})
        self.assertEqual(asked, [], "a film with a list, or with its choices made, is not asked about")

    def test_an_old_runs_step_record_is_dropped_when_the_film_is_queued_again(self):
        """Live-caught 2026-12-27: pipelines.json kept a removed film's record for ever, so the
        same film queued again opened with "download done" and a review count from October."""
        self._queue()
        pipes = os.path.join(self.d, "pipelines.json")
        with open(pipes, "w") as f:
            json.dump({self.PATH: {"steps": [{"key": "download", "status": "done"}]},
                       "/Media/other.mkv": {"steps": []}}, f)
        self.assertIn(self.PATH, server._persisted_pipelines())
        server.forget_pipeline(self.PATH)
        left = server._persisted_pipelines()
        self.assertNotIn(self.PATH, left)
        self.assertIn("/Media/other.mkv", left, "only the named film's record goes")
        server.forget_pipeline(self.PATH)                       # twice is harmless
        server.forget_pipeline("")
        os.remove(pipes)
        server.forget_pipeline(self.PATH)                       # and so is no file at all


class RenameRecordTests(_Maps):
    """Magnet's rename record is followed (engine/renames.py, ported from Visionary 2026-12-27)."""

    OLD = "/MediaVolume3/Movies/Drive (2011)/Drive (2011) [2160p HEVC].mkv"
    NEW = "/MediaVolume3/Movies/Drive (2011)/Drive (2011) [2160p HDR10 DV HEVC].mkv"

    def setUp(self):
        super().setUp()
        import renames
        self.renames = renames
        renames._STATUS.clear()
        self._say, self._followed = list(renames.SAY), list(renames.FOLLOWED)
        self._sup = server._SUP["supervisor"]
        self._events = list(server._SUP["events"])

    def tearDown(self):
        self.renames.SAY[:] = self._say
        self.renames.FOLLOWED[:] = self._followed
        server._SUP["supervisor"] = self._sup
        server._SUP["events"][:] = self._events
        super().tearDown()

    def _record(self):
        data = (json.dumps({"at": "2026-12-24T05:50:56Z", "old": "/queue" + self.OLD,
                            "new": "/queue" + self.NEW, "by": "rename", "kind": "file"})
                + "\n").encode()
        return lambda offset: (len(data), data[offset:])

    def _queue_drive(self):
        wl = worklist.new_list()
        worklist.add(wl, self.OLD, "PG")
        worklist.save(wl, worklist.list_path(self.d))

    def test_the_state_says_how_far_the_record_is_followed(self):
        st = server.build_state()
        self.assertEqual(st["renames"], {"offset": 0, "lines": 0, "at": None, "read_at": None,
                                         "error": None})
        self._queue_drive()
        self.renames.poll(self._record(), self.d)
        st = server.build_state()
        self.assertEqual(st["renames"]["lines"], 1)
        self.assertEqual(st["renames"]["at"], "2026-12-24T05:50:56Z")
        json.dumps(st["renames"])

    def test_the_film_keeps_its_name_in_the_queue_the_app_draws(self):
        self._queue_drive()
        self.renames.poll(self._record(), self.d)
        row = server.build_state()["queue"][0]
        self.assertEqual(row["remote_path"], self.OLD)

    def test_the_queue_has_one_lock_and_the_server_holds_that_one(self):
        self.assertIs(server._LOCK, worklist.LOCK)
        with server._LOCK:
            with worklist.LOCK:                     # a handler's helper may take it again
                pass

    def test_a_followed_film_is_unparked_and_the_log_says_so(self):
        class _Sup(object):
            def __init__(self):
                self.freed = []

            def unpark(self, paths):
                self.freed.append(list(paths))
        sup = _Sup()
        server._SUP["supervisor"] = sup
        self.renames.SAY[:] = [server._record_event]
        self.renames.FOLLOWED[:] = [server._films_renamed]
        self._queue_drive()
        self.renames.poll(self._record(), self.d)
        self.assertEqual(sup.freed, [[self.OLD]])
        texts = [e["text"] for e in server._SUP["events"] if e["kind"] == "film_renamed"]
        self.assertEqual(len(texts), 1)
        self.assertIn("HDR10 DV", texts[0])

    def test_with_no_supervisor_yet_a_followed_film_is_still_followed(self):
        server._SUP["supervisor"] = None
        self.renames.FOLLOWED[:] = [server._films_renamed]
        self._queue_drive()
        self.assertEqual(self.renames.poll(self._record(), self.d), 1)
        self.assertIsNone(server._SUP["supervisor"], "following a rename builds no runner")

    def test_the_runner_asks_this_servers_state_folder(self):
        self._queue_drive()
        from unittest import mock
        with mock.patch.object(self.renames, "fetch_record", self._record()):
            self.assertTrue(server._refresh_renames(self.OLD))
        wl, _why = worklist.load(worklist.list_path(self.d))
        self.assertEqual(wl["items"][0]["nas_path"], self.NEW)

    def test_importing_the_server_follows_nothing(self):
        """Only main() starts the reader: a test must never reach the NAS."""
        import threading
        self.assertFalse([t for t in threading.enumerate() if t.name == "renames"])

