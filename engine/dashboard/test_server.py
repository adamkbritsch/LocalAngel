"""Tests for the engine's HTTP surface. Pure logic only — no sockets."""
import ftplib
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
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
            server.state_answer()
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
        st = server.state_answer()
        for key in self.REVIEW_ERA:
            self.assertNotIn(key, st)
        # everything the page reads, and what the deploy script and Visionary ask
        for key in ("status", "status_line", "settings", "plex", "visionary", "renames",
                    "automation", "queue", "max_queue", "events"):
            self.assertIn(key, st)
        self.assertEqual(st["queue"][0]["fingerprint"], "fp1")
        self.assertLess(len(json.dumps(st)), 6000)

class TestState(_Maps):
    def test_lists_the_queue_with_bucket_counts(self):
        st = server.build_state()
        self.assertEqual(len(st["queue"]), 1)
        self.assertEqual(st["queue"][0]["counts"]["review"]["total"], 3)

    def test_max_queue_comes_from_the_pins(self):
        self.assertEqual(server.build_state()["max_queue"], 5)

    def test_an_unreadable_map_is_skipped_not_fatal(self):
        """One corrupt file must not take the whole queue down."""
        with open(os.path.join(self.d, "bad.json"), "w") as f:
            f.write("{truncated")
        self.assertEqual(len(server.build_state()["queue"]), 1)


class EditionsTests(_Maps):
    """A finished film's row says at which levels it was made: by the NAS, which is looked at behind the poll."""
    FILM = "/Media/Movies/A Film (2011)/A Film (2011) [2160p].mkv"
    G, PG = ("A Film (2011) [2160p] {edition-Filtered %s}.mkv" % x for x in ("G", "PG"))

    def setUp(self):
        super(EditionsTests, self).setUp()
        wl = worklist.new_list()
        worklist.add(wl, self.FILM, "G")
        wl["items"][-1]["fingerprint"] = "fp1"
        worklist.save(wl, worklist.list_path(self.d))
        self.addCleanup(mock.patch.stopall)
        mock.patch.dict(server._BESIDE, clear=True).start()
        mock.patch.dict(server.DECIDE_LOOKUPS, on=True).start()
        self.asked, self.names, self.waiting = [], [], []
        mock.patch.object(server, "_list_folders", self._listing).start()
        # A thread that runs when the test says so.
        mock.patch.object(server.threading, "Thread", lambda target, args=(), **_k: mock.Mock(start=lambda: self.waiting.append((target, args)))).start()

    def _listing(self, folders):
        self.asked.append(list(folders))
        if isinstance(self.names, Exception):
            raise self.names
        return {f: self.names and [(n, False) for n in self.names] for f in folders}

    def _look(self):
        while self.waiting:
            target, args = self.waiting.pop()
            target(*args)

    def _row(self, state="done", detail=None):
        row = {"fingerprint": "fp1", "state": state, "state_detail": "rendered " + self.G if detail is None else detail}
        with mock.patch.object(server, "_maps", return_value=[{"fingerprint": "fp1"}]), mock.patch.object(server, "_film_row", return_value=row):
            return server.build_state()["queue"][0].get("editions")

    def test_the_other_level_is_found_behind_the_poll(self):
        self.names = ["A Film (2011) [2160p].mkv", self.G, self.PG]
        self.assertEqual((self._row(), self.asked), (["G"], []), "the poll itself asks the NAS nothing")
        self._look()
        self.assertEqual((self._row(), self.asked), (["G", "PG"], [["/Media/Movies/A Film (2011)"]]))
        self._row()
        self._look()
        self.assertEqual(len(self.asked), 1, "not at every poll")

    def test_the_folder_finished_films_go_to_is_looked_into_too(self):
        server.settings_mod.set_settings({"deliver_to": "/Out"}, server.settings_path())
        beside, there = [(self.G, False)], [(self.PG, False), ("Another (2012) {edition-Filtered PG-13}.mkv", False)]
        with mock.patch.object(server, "_list_folders", lambda of: {f: there if f == "/Out" else beside for f in of}):
            self._row()
            self._look()
        self.assertEqual(self._row(), ["G", "PG"])
        server._BESIDE.clear()
        with mock.patch.object(server, "_list_folders", lambda of: {f: None if f == "/Out" else beside + there for f in of}):
            self._row()
            self._look()
        self.assertEqual(self._row(), ["G"], "one of the two did not answer: only the map's own is known")

    def test_an_edition_just_made_is_looked_for_at_once(self):
        self.names = [self.PG]
        self.assertEqual(self._row(detail="rendered " + self.PG), ["PG"])
        self._look()
        self.names = [self.PG, self.G]
        self.assertEqual(self._row(), ["G"])
        self._look()
        self.assertEqual(self._row(), ["G", "PG"])

    def test_a_nas_that_does_not_answer_leaves_what_is_known(self):
        for self.names in (OSError("away"), None, []):
            server._BESIDE.clear()
            self._row()
            self._look()
            self.assertEqual(self._row(), ["G"])
        self.names = [self.G, self.PG]
        server._BESIDE.clear()
        self._row()
        self._look()
        self.names = OSError("away")
        with mock.patch.object(server.time, "time", return_value=server.time.time() + 1000):
            self._row()
            self._look()
            self.assertEqual(self._row(), ["G", "PG"])

    def test_a_film_that_waits_to_be_made_again_says_what_there_is_of_it(self):
        """Live 2026-12-30: made at two levels, then put up for another edition, and its line knew of none."""
        self.names = ["A Film (2011) [2160p].mkv", self.G, self.PG]
        self.assertEqual(self._row(), ["G"])
        self._look()
        self.assertEqual(self._row("unscanned", ""), [], "its map says nothing, and the folder is looked into anew")
        self._look()
        self.assertEqual(self._row("unscanned", ""), ["G", "PG"])
        self.names = ["A Film (2011) [2160p].mkv"]
        server._BESIDE.clear()
        self._row("unscanned", "")
        self._look()
        self.assertEqual(self._row("unscanned", ""), [], "never made")

    def _gone(self, **more):
        row = dict({"fingerprint": "fp1", "state": "done", "state_detail": "rendered " + self.G}, **more)
        server._BESIDE.clear()
        for _ in range(2):
            with mock.patch.object(server, "_maps", return_value=[{"fingerprint": "fp1"}]), mock.patch.object(server, "_film_row", return_value=dict(row)):
                out = server.build_state()["queue"][0]
            self._look()
        return out["gone"], out["editions"]

    def test_a_finished_file_that_is_not_there_any_more_is_said_to_be_gone(self):
        film = "A Film (2011) [2160p].mkv"
        for self.names, says in (([film, self.G], (False, ["G"])), ([film], (True, [])), ([film, self.PG], (True, ["PG"])),
                                 (None, (False, ["G"])), ([], (False, ["G"])), (OSError("away"), (False, ["G"]))):
            self.assertEqual(self._gone(), says, self.names)
        self.names = [film]
        self.assertEqual(self._gone(state="pass1_queued", state_detail=""), (False, []), "it waits to be made again")

    def test_where_it_was_put_is_asked_and_not_where_films_go_today(self):
        """Finished films went to a folder of their own, and the choice was changed since."""
        film, held = [("A Film (2011) [2160p].mkv", False)], {"/Out": [(self.G, False)], "/New": [("x.mkv", False)]}
        with mock.patch.object(server, "_list_folders", lambda of: {f: held.get(f, film) for f in of}):
            self.assertEqual(self._gone(delivered="/Out/" + self.G)[0], False)
            server.settings_mod.set_settings({"deliver_to": "/New"}, server.settings_path())
            self.assertEqual(self._gone(delivered="/Out/" + self.G)[0], False)
            self.assertEqual(self._gone()[0], False, "an old map does not say where it was put")
            held["/Out"] = [("y.mkv", False)]
            self.assertEqual(self._gone(delivered="/Out/" + self.G)[0], True)
            held["/Out"] = None
            self.assertEqual(self._gone(delivered="/Out/" + self.G)[0], False, "that folder does not answer")

    def test_a_film_that_is_being_made_has_none_and_nothing_is_asked(self):
        self.assertIsNone(self._row("pass2_running", ""))
        self.assertEqual(self.waiting, [])
        server.DECIDE_LOOKUPS["on"] = False
        self.assertEqual((self._row(), self.waiting), (["G"], []), "a test or a tool never reaches the NAS")


class LivePipelineTests(_Maps):
    """2026-10-06: one has to see what is happening."""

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
        self.assertEqual((st["status_line"], st["at_work"]), ("", None))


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
    """The one line of the header: what is being done at this moment, and nothing while no film is active
    (decided 2026-12-29). Why a film is not being made is said in its own pane."""
    ON = {"running": True, "enabled": True}
    TITLE = "Drive (2011) {edition-Theatrical} [2160p].mkv"

    @staticmethod
    def row(**kw):
        return dict({"remote_path": "/M/a.mkv", "title": StatusLineTests.TITLE, "state": "unscanned", "plan": {},
                     "tier": "G", "active": True, "after": None}, **kw)

    def test_nothing_where_no_film_is_active(self):
        rows = [self.row(active=False), self.row(active=False, state="failed"), self.row(active=False, state="done")]
        for auto in (self.ON, {"running": False}, {"running": True, "enabled": False, "current": ["pass1", "/M/a.mkv"]},
                     {"running": False, "last_error": "OSError: x265 exited 1"}):
            self.assertEqual((server.status_line(auto, rows), server.at_work(auto, rows)), ("", None), auto)
            self.assertEqual(server.status_line(auto, []), "")

    def test_an_active_film_the_engine_could_not_begin_says_why(self):
        self.assertEqual(server.status_line({"running": False, "last_error": "no scan function"}, [self.row()]),
                         "The engine is off: no scan function")

    def test_working_names_the_film_the_step_and_how_far_it_is(self):
        """The count is what moves: it comes apart, so that a narrow screen cuts something else."""
        steps = [dict(key="render", title="Render", status="running", total=None, done=0,
                      detail="describing what is behind the black screens (133 of 140)")]
        auto = dict(self.ON, current=["pass2", "/M/a.mkv"])
        row = self.row(pipeline={"steps": steps, "summary": "Render"})
        self.assertEqual(server.at_work(auto, [row]), {
            "film": "Drive (2011), Theatrical", "path": "/M/a.mkv",
            "step": "render, describing what is behind the black screens", "count": "133 of 140"})
        self.assertEqual(server.status_line(auto, [row]), "Drive (2011), Theatrical: render, describing "
                         "what is behind the black screens, 133 of 140")
        steps[0].update(detail="listening to the finished sound once more (42%)")
        self.assertEqual(server.at_work(auto, [row])["count"], "42%")
        steps[0].update(total=200, done=113, detail="")
        self.assertEqual(server.at_work(auto, [row])["count"], "56%")
        self.assertEqual(server.status_line(auto, [self.row(pipeline={"summary": "waiting: someone is streaming from Plex"})]),
                         "Drive (2011), Theatrical: waiting: someone is streaming from Plex")
        for still in ({"enabled": False}, {"running": False}, {"ai_paused": True}):
            self.assertIsNone(server.at_work(dict(auto, **still), [row]), still)

    def test_between_two_films_it_is_the_one_whose_turn_comes(self):
        a = self.row(active=False)                       # deactivated, and its pass is on its way out
        b = self.row(remote_path="/M/b.mkv", title="B (2001).mkv")
        c = self.row(remote_path="/M/c.mkv", title="C (2002).mkv", after="B (2001)")
        for current in (["pass1", "/M/a.mkv"], None):
            self.assertEqual(server.status_line(dict(self.ON, current=current), [a, c, b]), "B (2001): starting")


class ShortNameTests(unittest.TestCase):
    def test_release_tags_and_extension_go(self):
        self.assertEqual(server.short_name(
            "Drive (2011) {edition-Theatrical} [2160p UHD BluRay HEVC 10bit TrueHD 7.1 Atmos].mkv"),
            "Drive (2011), Theatrical")
        self.assertEqual(server.short_name("a.mkv"), "a")
        self.assertEqual(server.short_name("Les Mis\xc3\xa9rables (2012) [2160p].mkv"), "Les Mis\u00e9rables (2012)", "as it is written, not as the NAS sends it")
        row = server._film_row({"source_name": "Les Mis\xc3\xa9rables (2012).mkv"})
        self.assertEqual((row["title"], row["source_name"]), ("Les Mis\u00e9rables (2012).mkv", "Les Mis\xc3\xa9rables (2012).mkv"), "it is found by the other")
        self.assertEqual(server.short_name("S.W.A.T [2160p].mkv"), "S.W.A.T", "its extension went with the tags")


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
                ("download_parked", {"why": "no room."}, "Drive (2011) is set aside: no room."),
                ("scanned_again", {"why": "the word list has changed since its scan"},
                 "Drive (2011) is scanned again: the word list has changed since its scan."),
                ("sent_back_to_review", {"why": "2 marks have no answer"}, "Drive (2011) cannot be made yet: 2 marks have no answer."),
                ("error", {"kind": "pass1", "error": "KeyError: 'x'", "traceback": "Traceback ..."}, "Something went wrong with Drive (2011): KeyError: 'x'."),
                ("map_unusable", {"why": "not a map"}, "The scan of Drive (2011) cannot be read: not a map."),
                ("film_renamed", {"now": "/M/Drive (2011) [1080p].mkv"}, "Drive (2011) was renamed or moved on the NAS: Drive (2011) [1080p].mkv."),
                ("cleanup", {"freed_bytes": 37143843083}, "Freed 37 GB on the engine's disk."),
                ("cleanup", {"freed_bytes": 41000000}, "Freed 41 MB on the engine's disk.")):
            self.assertEqual(server.event_text(kind, dict(detail, path=self.FILM)), said)
        self.assertEqual(server.event_text("error", {"error": "no NAS password"}), "Something went wrong: no NAS password.")
        self.assertEqual(server.event_text("stage_discard_failed", {"path": None, "why": "the NAS is away"}),
                         "A half-sent edition could not be taken off the NAS: the NAS is away.")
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


class TestSubmitGate(_Maps):
    def test_refused_while_gating_moments_are_undecided(self):
        ready, reason = segmap.ready_for_pass2(self.sm)
        self.assertFalse(ready)
        self.assertIn("undecided", reason)

    def test_low_confidence_does_not_block(self):
        """m3 is low_confidence and stays pending; the other three decide the gate."""
        for mid, dec in (("m0", "blackout"), ("m1", "mute"), ("m2", "mute")):
            next(m for m in self.sm["moments"] if m["id"] == mid)["decision"] = dec
        self.assertTrue(segmap.ready_for_pass2(self.sm)[0])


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


class TestYourLibrary(unittest.TestCase):
    def test_the_page_is_told_of_everything_on_the_nas_with_the_marks_of_the_queue(self):
        lib = {"at": 1, "error": "the NAS is asleep", "movies": [server.catalog.entry("/M/Movies/Up (2009)")], "shows": []}
        with mock.patch.object(server, "_library", return_value=lib), mock.patch.object(server.catalog, "gather_soon"), \
                mock.patch.object(server.vabackup, "known", return_value=[]), \
                mock.patch.object(server.catalog, "plex_rated", return_value={"at": 0, "movie": [], "show": []}), \
                mock.patch.object(server.worklist, "load", return_value=({"items": [{"remote_path": "/M/Movies/Up (2009)/Up.mkv"}]}, None)):
            got, code = server.catalog_get({"page": "library"})
        self.assertEqual((code, got["ok"], got["library_error"]), (200, True, "the NAS is asleep"))
        self.assertEqual([(w["title"], w["group"], w["queued"]) for w in got["works"]], [("Up", "R", ["/M/Movies/Up (2009)/Up.mkv"])])

    def test_a_poster_goes_out_as_a_picture_and_what_is_none_as_not_found(self):
        for got, code in (((b"\xff\xd8\xffpic", "image/jpeg"), 200), (None, 404)):
            handler, out = mock.Mock(path="/api/poster?of=5-6"), []
            handler.send_response.side_effect = out.append
            handler._json.side_effect = lambda body, status: out.append(status)
            with mock.patch.object(server.posters, "picture", return_value=got) as asked, mock.patch.object(server.catalog, "plex_rated", return_value={}):
                server.Handler._poster(handler)
            self.assertEqual((out, asked.call_args[0][0]), ([code], "5-6"))
            if got:
                handler.wfile.write.assert_called_once_with(got[0])
                self.assertIn(mock.call("Content-Type", "image/jpeg"), handler.send_header.call_args_list)


class TestUnnamed(unittest.TestCase):
    def test_every_answer_goes_out_without_the_name_and_no_sentence_of_the_log_has_it(self):
        sent = []
        handler = mock.Mock(_body=lambda body, kind: sent.append(json.loads(body)))
        server.Handler._json(handler, {"error": "VidAngel could not be reached (timed out)", "path": "/M/VidAngel.mkv"})
        self.assertEqual(sent, [{"error": "The filter list could not be reached (timed out)", "path": "/M/VidAngel.mkv"}])
        for kind in server.EVENT_WORDS:
            self.assertNotIn("vidangel", server.event_text(kind, {"path": "/M/Up (2009).mkv", "why": "x"}).lower())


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

    def test_a_volume_that_did_not_answer_is_named_beside_the_shows_that_are_there(self):
        import series
        with mock.patch("transfer.connect"), mock.patch("series.list_series", return_value=["Show A (2010)"]), \
                mock.patch("series.tv_roots", return_value=["/Media/TV-Shows", "/MediaVolume2/TV-Shows"]), \
                mock.patch("series.show_path", side_effect=lambda n: "/Media/TV-Shows/" + n), mock.patch.object(series, "UNREAD", ["/MediaVolume2/TV-Shows"]):
            body, _code = server._library_action({"mode": "tv"})
        self.assertEqual([r["name"] for r in body["rows"]], ["Show A (2010)"])
        self.assertIn("/MediaVolume2/TV-Shows did not answer", body["error"])

    def test_a_film_folder_that_did_not_answer_is_no_empty_folder(self):
        with mock.patch("transfer.connect") as connect:
            connect.return_value.mlsd.side_effect = connect.return_value.nlst.side_effect = TimeoutError("timed out")
            body, _code = server._library_action({"path": "/Media/Movies"})
        self.assertIn("could not be read", body["error"])

    def test_an_unreachable_nas_reports_an_error_not_an_empty_root(self):
        with mock.patch("transfer.connect", side_effect=OSError("ftp down")), mock.patch("series.tv_roots", return_value=["/Media/TV-Shows"]):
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

    def test_a_title_that_is_g_or_pg_itself_is_told_and_its_own_folder_shows_its_files(self):
        """The panel leaves out the rows that say "mild" and finds them by name (web/panels.js)."""
        known = {"movie": [{"title": "Paddington", "year": 2014, "rating": "PG"}, {"title": "Drive", "year": 2011, "rating": "R"}],
                 "show": [{"title": "Psych", "year": 2006, "rating": "TV-PG"}]}

        def browse(path, *names, **kw):
            with mock.patch("transfer.connect"), mock.patch.object(server.vabackup, "known", **(kw or {"side_effect": lambda root, kind: known[kind]})), \
                    mock.patch("transfer.ftp_listdir_typed", return_value=[(n, 5, not n.endswith(".mkv")) for n in names]):
                body, _code = server._library_action({"path": path})
            self.assertIsNone(body["error"])
            return {r["name"]: r.get("mild") for r in body["rows"]}
        root = ("Drive (2011)", "Paddington (2014)", "Paddington in Oz (2031)")
        self.assertEqual(browse("/Media/Movies", *root), {root[0]: None, root[1]: True, root[2]: None})
        self.assertEqual(browse("/Media/Movies/Paddington (2014)", "Paddington (2014) [2160p].mkv"), {"Paddington (2014) [2160p].mkv": None})
        self.assertEqual(browse("/Media/Movies", *root, side_effect=OSError("no copy")), dict.fromkeys(root), "nothing is known: all are shown")
        with mock.patch("transfer.connect"), mock.patch.object(server.vabackup, "known", side_effect=lambda root, kind: known[kind]), \
                mock.patch("series.tv_roots", return_value=["/Media/TV-Shows"]), \
                mock.patch("series.list_series", return_value=["Heroes (2006)", "Psych (2006)"]), mock.patch("series.show_path", side_effect=lambda n: "/Media/TV-Shows/" + n):
            body, _code = server._library_action({"mode": "tv"})
        self.assertEqual([r.get("mild") for r in body["rows"]], [None, True])

    def test_what_vidangel_does_not_know_goes_by_plexs_last_answer_and_nobody_is_asked(self):
        names = ["Aladdin (1992)", "WALL\xc2\xb7E (2008)", "Heat (1995)"]
        plex = {"at": 1, "show": [], "movie": [{"title": "Aladdin", "year": 1992, "rating": "G"}, {"title": "WALL\u00b7E", "year": 2008, "rating": "G"}]}
        with mock.patch("transfer.connect"), mock.patch.object(server.vabackup, "known", return_value=[]), \
                mock.patch("transfer.ftp_listdir_typed", return_value=[(n, 5, True) for n in names]), \
                mock.patch.object(server.catalog, "plex_rated", return_value=plex), mock.patch("urllib.request.urlopen") as web:
            body, _code = server._library_action({"path": "/Media/Movies"})
            web.assert_not_called()
        self.assertEqual({r["name"]: r.get("mild") for r in body["rows"]}, {"Aladdin (1992)": True, "WALL\u00b7E (2008)": True, "Heat (1995)": None},
                         "a name reads as it is written")
        self.assertIn("/Media/Movies/WALL\xc2\xb7E (2008)", [r["path"] for r in body["rows"]], "the path stays as the NAS knows it")

    def test_a_browse_without_a_path_opens_the_first_film_folder(self):
        with mock.patch.object(server.folders, "chosen", return_value=["/A/Films", "/B/Films"]), mock.patch("transfer.connect"), \
                mock.patch("transfer.ftp_listdir_typed", return_value=[("Drive (2011)", 0, True), ("@eaDir", 0, True)]):
            body, code = server._library_action({})
        self.assertEqual((code, body["path"], [r["name"] for r in body["rows"]]), (200, "/A/Films", ["Drive (2011)"]))

    def test_a_browse_with_no_folder_chosen_says_so(self):
        with mock.patch.object(server.folders, "chosen", return_value=[]), mock.patch("transfer.connect") as connect:
            for mode, kind in (("movies", "movies"), ("tv", "shows")):
                body, code = server._library_action({"mode": mode})
                self.assertEqual((code, body), (200, {"path": None, "rows": [], "error": server.folders.NONE[kind]}))
        connect.assert_not_called()

    def test_a_folder_that_is_not_there_is_said_and_no_sign_in_with_it(self):
        gone = mock.Mock(**{"cwd.side_effect": ftplib.error_perm("550 no")})
        with mock.patch("transfer.connect", return_value=gone), mock.patch("transfer.ftp_listdir_typed", return_value=[]):
            body, _code = server._library_action({"path": "/A/Nothing"})
        self.assertIn("could not be read", body["error"])
        with mock.patch("transfer.ftp_settings", return_value={"user": "somebody", "passwd": "secret-word"}), \
                mock.patch("transfer.connect", side_effect=OSError("530 somebody secret-word refused")):
            body, _code = server._library_action({"path": "/A"})
        self.assertNotIn("somebody", body["error"])
        self.assertNotIn("secret-word", body["error"])


class FolderTests(_Maps):
    """GET and POST /api/folders. What a change does is in test_folders."""

    def setUp(self):
        super().setUp()
        self.lib = {"folders": {"/A/Films": {"titles": 3, "away": False}}}
        for p in (mock.patch.object(server, "_library", lambda: self.lib), mock.patch("transfer._config", lambda: {})):
            p.start()
            self.addCleanup(p.stop)

    def test_the_answer_after_a_change_is_what_stands(self):
        def change(kind, action, path, where):
            self.assertEqual((kind, action, path, where), ("movies", "add", "/A/Films", server.settings_path()))
            server.settings_mod.set_settings({"movie_folders": [path]}, where)
        with mock.patch.object(server.folders, "change", change):
            body, code = server.folders_action({"kind": "movies", "action": "add", "path": "/A/Films"})
        self.assertEqual((code, body["ok"], body["movies"]), (200, True, [{"path": "/A/Films", "name": "/A/Films", "titles": 3, "away": False}]))

    def test_a_refusal_comes_with_its_reason(self):
        with mock.patch.object(server.folders, "change", return_value="The last folder stays. Add another one first."):
            body, code = server.folders_action({"kind": "movies", "action": "remove", "path": "/A/Films"})
        self.assertEqual((code, body), (400, {"ok": False, "reason": "The last folder stays. Add another one first."}))
        self.assertEqual(server.folders_action({"kind": "movies", "action": "add"})[1], 400)

    def test_the_lists_are_not_changed_past_the_check(self):
        """POST /api/settings would keep a folder nobody has read."""
        for key in ("movie_folders", "show_folders"):
            self.assertEqual(server.apply_settings({key: ["/Nowhere"], "plex_throttle": False}, None)[0], 400)
        self.assertFalse(os.path.exists(server.settings_path()))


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
        server.settings_mod.set_settings({"movie_folders": ["/Media/Movies", "/MediaVolume2/Movies"], "show_folders": ["/Media/TV-Shows"]},
                                         server.settings_path())
        self.folders = {"/Media/Movies": [("Drive (2011)", 0, True)], "/MediaVolume2/Movies": [], "/Media/TV-Shows": [],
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
        page, _ = server.catalog_get({"page": "titles", "genre": "crime", "ratings": "R"})
        self.assertEqual(page["works"][0]["path"], "/Media/Movies/Drive (2011)")
        self.assertEqual(server.catalog_get({"page": "titles", "ratings": "none"})[0]["works"], [])
        self.assertEqual(server.catalog_get({"page": "home", "ratings": "none"})[0]["rows"], [], "Browse's tabs reach its shelves")
        with mock.patch.object(server.vidangel, "sitemap_movie_slugs", return_value=[]):
            page, _ = server.catalog_get({"page": "search", "q": "drive"})
        self.assertEqual(len(page["works"]), 1)
        page, _ = server.catalog_get({"page": "title", "kind": "movie", "slug": "drive-6bfce"})
        self.assertEqual([f["path"] for f in page["title"]["files"]], ["/Media/Movies/Drive (2011)/Drive (2011).mkv"])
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

    def test_a_film_that_was_renamed_is_found_where_it_is_today(self):
        added, now = "/Media/Movies/drive/drive.mkv", "/Media/Movies/Drive (2011)/Drive (2011).mkv"
        with mock.patch.object(server.worklist, "load", return_value=({"items": [{"remote_path": added, "nas_path": now}]}, None)):
            page, _ = server.catalog_get({"page": "title", "kind": "movie", "slug": "drive-6bfce"})
        self.assertEqual((page["title"]["status"], page["title"]["path"]), ("queued", added))

    def test_with_no_folder_chosen_the_pages_say_so_and_call_nothing_missing(self):
        page, _ = server.catalog_get({"page": "library"})
        self.assertFalse(page["no_folders"])
        os.remove(server.settings_path())
        self.connect.reset_mock()
        page, code = server.catalog_get({"page": "home", "kind": "movie"})
        self.assertEqual((code, page["no_folders"], page["library_error"], page["rows"][0]["works"][0]["status"]), (200, True, None, None))
        page, _ = server.catalog_get({"page": "library"})
        self.assertEqual((page["ok"], page["works"], page["no_folders"]), (True, [], True))
        self.connect.assert_not_called()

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


class WhereItListensTests(unittest.TestCase):
    def test_nobody_reaches_the_engine_but_through_this_machine(self):
        """The relay and every tool ask on 127.0.0.1. On every address, the whole home network could talk to
        it, over plain http, where a token that is sent can be read."""
        with tempfile.TemporaryDirectory() as d, mock.patch.object(server, "MAPS_DIR", d), \
                mock.patch.dict(server.DECIDE_LOOKUPS), mock.patch.object(server, "Listener") as listener:
            for start in ("ensure_remote_token", "recheck_decides", "start_asking_the_noes",
                          "start_following_renames", "start_backup", "supervisor"):
                p = mock.patch.object(server, start)
                p.start()
                self.addCleanup(p.stop)
            self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
            seen = []
            listener.return_value.serve_forever.side_effect = lambda: seen.append(signal.getsignal(signal.SIGTERM))
            server.main()
            with mock.patch.object(server.runners, "end_by") as end:
                seen[0](signal.SIGTERM, None)
            end.assert_called_once_with(server._SUP["supervisor"], signal.SIGTERM)
        self.assertEqual(listener.call_args[0][0], ("127.0.0.1", 8766))
        listener.return_value.serve_forever.assert_called_once_with()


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

    def test_what_the_old_review_screens_asked_for_is_gone(self):
        for path in ("/api/asset?path=/etc/hosts", "/api/movie?path=/Media/a.mkv"):
            self.assertEqual(self._ask(path)[0], 404, path)
        for path in ("/api/bulk", "/api/box", "/api/trim", "/api/select", "/api/submit"):
            self.assertEqual(self._ask(path, method="POST", body="{}")[0], 404, path)

    def test_the_page_opens_for_its_owner_and_says_nothing_to_anybody_else(self):
        code, body, r = self._ask("/", self.RELAYED)
        self.assertEqual((code, r.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        self.assertIn(b"LocalAngel", body)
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

    def test_a_request_that_stops_half_way_does_not_hold_a_thread_for_good(self):
        """A phone out of reach in the middle of a press: nothing ever comes, and nothing ever closes."""
        import socket
        self.assertTrue(server.Handler.timeout)
        with mock.patch.object(server.Handler, "timeout", 0.3), \
                socket.create_connection(self.srv.server_address, timeout=5) as s:
            s.sendall(b"POST /api/gone HTTP/1.1\r\nHost: localhost\r\nContent-Length: 10\r\n\r\nab")
            self.assertEqual(s.recv(1000), b"", "let go of, and nothing done")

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


class RemoteAuthTests(unittest.TestCase):
    """Who may call the engine from another machine (review 2026-12-27). The handler's check was
    untestable where it lived and did more than its comment said: `?token=` opened EVERY route, so
    the remote password travelled in the URL of ordinary API calls, and it was compared with `==`."""

    TOKEN = "a" * 32

    def test_loopback_is_trusted_without_a_token(self):
        for ip in ("127.0.0.1", "::1"):
            self.assertTrue(server.authorized(ip, None, ""))

    def test_a_remote_caller_needs_the_header_token(self):
        self.assertTrue(server.authorized("100.1.2.3", self.TOKEN, self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", "b" * 32, self.TOKEN))
        self.assertFalse(server.authorized("100.1.2.3", None, self.TOKEN))

    def test_no_token_on_disk_means_no_remote_access_at_all(self):
        self.assertFalse(server.authorized("100.1.2.3", "", ""))
        self.assertFalse(server.authorized("100.1.2.3", None, ""))

    def test_a_token_in_an_address_opens_nothing(self):
        """Two routes took one, for a player that could set no header. They went with the review
        screens on 2026-12-28, and so did the only reason to put a password in an address."""
        for path in ("/api/movie", "/api/asset", "/api/state"):
            self.assertTrue(server.why_not("100.1.2.3", {}, "GET", path + "?token=" + self.TOKEN, self.TOKEN,
                                           owner=lambda: None), path)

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


class AiPauseStatusTests(unittest.TestCase):
    """The engine published `ai_paused` and nothing read it (review 2026-12-27): a scan frozen for
    a chat showed "Scanning ..." with a bar that never moved."""

    def test_a_frozen_pass_says_it_is_paused_and_why(self):
        line = server.status_line({"running": True, "enabled": True, "ai_paused": True,
                                   "current": ["pass1", "/Media/a.mkv"]},
                                  [{"remote_path": "/Media/a.mkv", "title": "A", "active": True}])
        self.assertIn("Paused", line)
        self.assertIn("AI", line)
        self.assertNotIn("Preparing", line)

    def test_paused_with_nothing_running_still_says_so(self):
        line = server.status_line({"running": True, "enabled": True, "ai_paused": True,
                                   "waiting": 2}, [{"active": True}])
        self.assertIn("Paused", line)

    def test_with_no_film_active_there_is_nothing_to_say(self):
        self.assertEqual(server.status_line({"running": True, "ai_paused": True}, [{"active": False}]), "")


class ActivateTests(_Maps):
    """Activate and Deactivate are each film's own (decided 2026-12-29): in its pane, not at the top of the page."""
    A, B, C = "/M/A (2001)/A (2001).mkv", "/M/B (2002)/B (2002).mkv", "/M/C (2003)/C (2003).mkv"
    CHOSEN = {"groups": {}, "tags": {}}

    class _Sup(object):
        """What of the runner the server uses. `pressed` runs in the moment it is switched off."""
        last_error = lease_state = stopped_because = current = None
        ai_paused, scratch, pressed = False, "/", staticmethod(lambda: None)

        def __init__(self, on=False, starts=True):
            self.on, self.starts, self.did = on, starts, []

        def start(self):
            self.did.append("on")
            was, self.on = self.on, self.starts
            return self.starts and not was

        def disarm(self):
            self.did.append("off")
            self.on = False
            self.pressed()

        def running(self):
            return self.on
        armed = running

        def unpark(self, paths, why=""):
            pass

        def parked(self):
            return {}

        def pipeline_for(self, path):
            return None

        def load_maps(self):
            return {}

    def _films(self, sup=None, **active):
        wl = worklist.new_list()
        for path in (self.A, self.B, self.C):
            worklist.add(wl, path, "PG")
            wl["items"][-1].update(decide="needed", plan=dict(self.CHOSEN), active=path in active.get("active", ()))
        worklist.save(wl, worklist.list_path(self.d))
        self.addCleanup(server._SUP.__setitem__, "supervisor", server._SUP["supervisor"])
        server._SUP["supervisor"] = sup
        return sup

    def _active(self):
        return [i["remote_path"] for i in worklist.lined_up(worklist.load(worklist.list_path(self.d))[0])]

    def test_activating_a_film_activates_that_film_and_turns_the_engine_on(self):
        sup = self._films(self._Sup())
        self.assertEqual(server.start_film(self.B, self.CHOSEN), (True, "activated"))
        self.assertEqual((self._active(), sup.did), ([self.B], ["on"]))
        self.assertTrue(server.start_film(self.A, self.CHOSEN)[0], "the engine is on already, and that is no failure")
        self.assertEqual(self._active(), [self.A, self.B])

    def test_an_engine_that_does_not_start_says_why_and_the_film_is_not_active(self):
        sup = self._films(self._Sup(starts=False))
        sup.last_error = "no scan function"
        self.assertEqual(server.start_film(self.A, self.CHOSEN), (False, "no scan function"))
        self.assertEqual(self._active(), [])

    def test_the_pane_says_which_film_it_starts_after(self):
        self._films(self._Sup(on=True), active=(self.A, self.C))
        rows = lambda: [r for r in server.build_state()["queue"] if r.get("remote_path")]
        self.assertEqual([(r["active"], r.get("after")) for r in rows()],
                         [(True, None), (False, None), (True, "A (2001)")])
        path = worklist.list_path(self.d)
        wl, _w = worklist.load(path)
        worklist.take_up(wl, self.C)
        worklist.save(wl, path)
        self.assertEqual([r.get("after") for r in rows()], ["C (2003)", None, None])

    def test_deactivating_one_leaves_the_others_and_the_engine_alone(self):
        sup = self._films(self._Sup(on=True), active=(self.A, self.B))
        token = server.cancel.token(self.A)
        self.addCleanup(server.cancel.release, self.A)
        self.assertEqual(server.stop_film(self.A), (True, "deactivated"))
        self.assertTrue(token.is_set(), "it stops now, not at the end of its pass")
        self.assertEqual((self._active(), sup.did), ([self.B], []))

    def test_deactivating_the_last_one_switches_the_engine_off(self):
        sup = self._films(self._Sup(on=True), active=(self.A,))
        self.assertTrue(server.stop_film(self.A)[0])
        self.assertEqual((self._active(), sup.did), ([], ["off"]))
        self.assertEqual(server.stop_film("/M/gone.mkv"), (False, "not queued"))

    def test_one_activated_while_the_last_was_being_switched_off_is_not_lost(self):
        sup = self._films(self._Sup(on=True), active=(self.A,))
        sup.pressed = lambda: server._switch_film(self.B, True)
        server.stop_film(self.A)
        self.assertEqual((self._active(), sup.did, sup.on), ([self.B], ["off", "on"], True))

    def test_after_a_restart_the_active_films_go_on(self):
        sup = self._films(self._Sup(), active=(self.B,))
        self.assertTrue(server.carry_on(sup))
        self.assertEqual((self._active(), sup.did), ([self.B], ["on"]))
        sup = self._films(self._Sup())
        self.assertFalse(server.carry_on(sup))
        self.assertEqual(sup.did, [], "none was active: it stays off")

    def test_the_switch_for_all_of_them_still_answers(self):
        """Scripts press it. It activates what was started once, not what waits for its filters."""
        self._films(self._Sup())
        path = worklist.list_path(self.d)
        wl, _w = worklist.load(path)
        wl["items"][1]["plan"] = None
        worklist.save(wl, path)
        server.switch_all(True)
        self.assertEqual(self._active(), [self.A, self.C])
        server.switch_all(False)
        self.assertEqual(self._active(), [])

    def _lacking(self, **lacks):
        self._films()
        path = worklist.list_path(self.d)
        wl, _w = worklist.load(path)
        wl["items"][0]["lacks"] = lacks
        worklist.save(wl, path)
        return wl["items"]

    def test_no_room_stands_in_the_buttons_place_until_there_is(self):
        items = self._lacking(room={"size": 30 * 1024 ** 3, "held": 0.0})
        self.assertIn("more room", server._cannot_start(items, free=20.0)[self.A])
        self.assertEqual(server._cannot_start(items, free=900.0), {})
        with mock.patch.object(server.diskroom, "free_gb", lambda _p: 20.0):
            row = server.build_state()["queue"][0]
        self.assertIn("more room", row["cannot"])

    def test_a_file_that_is_gone_stands_there_until_it_is_back(self):
        items = self._lacking(file=True)
        self.addCleanup(server._THERE.clear)
        rows = {os.path.dirname(self.A): [("other.mkv", False)]}
        with mock.patch.object(server, "_list_folders", lambda _roots: rows), \
                mock.patch.dict(server.DECIDE_LOOKUPS, {"on": True}), \
                mock.patch.object(server.threading, "Thread", lambda target, args, **_k: mock.Mock(start=lambda: target(*args))):
            for now in (1000.0, 1010.0, 2000.0):
                self.assertEqual(server._cannot_start(items, now=now), {self.A: "its file is not on the NAS"})
            rows[os.path.dirname(self.A)].append((os.path.basename(self.A), False))
            server._cannot_start(items, now=2010.0)
            self.assertIn(self.A, server._cannot_start(items, now=2020.0), "the NAS is asked now and then, not by every poll")
            server._cannot_start(items, now=3000.0)
            self.assertEqual(server._cannot_start(items, now=3001.0), {})

    def test_stop_is_asked_over_http(self):
        import http.client
        import threading
        self._films(self._Sup(on=True), active=(self.A, self.B))
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with mock.patch.object(server.Handler, "log_message", lambda *_a: None):
            for path, code in ((self.A, 200), ("/M/gone.mkv", 400)):
                c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
                c.request("POST", "/api/stop", json.dumps({"remote_path": path}), {"Content-Type": "application/json"})
                self.assertEqual(c.getresponse().status, code)
                c.close()
        self.assertEqual(self._active(), [self.B])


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
    # page said "there are no filters for this title" and Start was refused, for a film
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

    # ANOTHER EDITION OF A FINISHED FILM (2026-12-28; user: as on VidAngel). On VidAngel a title's filters
    # can be changed and the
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
        for active, said in ((True, "already"), (False, "still being stopped")):
            self._queue(decide="needed", fingerprint="fp1", active=active)
            with self._working_on(self.PATH, "pass2"):
                ok, why = server.start_film(self.PATH, {"groups": {}}, tier="G", arm=lambda: None)
            self.assertFalse(ok)
            self.assertIn(said, why)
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

    def test_the_page_is_told_the_settings_and_which_entry_is_under_which(self):
        self._queue(decide="needed")
        view = server.plan_view(self.PATH, fetch=self._carried)
        rows = {s["key"]: s for s in view["settings"]}
        self.assertEqual([s["key"] for s in view["settings"]], list(server.plan_mod.SETTINGS))
        never = {"G": True, "PG": False, "PG-13": False}
        self.assertEqual(rows["mild"], {"key": "mild", "name": "Mild swear words", "starts": never, "without": never, "trust": True, "read": False, "at": ["G"], "heard": True})
        self.assertEqual([k for k in rows if rows[k]["read"]], ["nudity", "sex", "suggestive", "violence", "graphic", "gore", "drugs", "medical"], "what a reading of the film answers for")
        self.assertEqual((rows["graphic"]["starts"], rows["graphic"]["without"]), ({"G": True, "PG": "PG", "PG-13": "PG-13"}, {"G": True, "PG": True, "PG-13": True}))
        self.assertEqual([k for k, s in rows.items() if not s["trust"]], ["silly"])
        self.assertFalse(rows["kissing"]["heard"])
        self.assertEqual(rows["shots"]["heard"], server.plan_mod.has_violent_scene(self._carried(self.PATH, None)[0]["tags"]))
        self.assertEqual({t["set"] for g in view["groups"] if g["key"] == "word:hell" for t in g["tags"]}, {"mild"})

    def test_what_was_put_on_a_rating_goes_with_start_and_is_told_to_the_page(self):
        for sent, told in (({"groups": {"scene:Sex": "PG-13"}, "set": {"trust": False, "gore": "PG"}}, ("PG-13", "PG")),
                           ({"groups": {"scene:Sex": "trust"}, "set": {"trust": False, "gore": "trust"}}, ("PG", "PG"))):     # a page from before there were two
            self._finished()
            self.assertTrue(server.start_film(self.PATH, sent, tier="PG", arm=lambda: None)[0])
            plan = self._item()["plan"]
            self.assertEqual((plan["groups"], plan["set"], plan["rule"]), ({"scene:Sex": told[0]}, {"trust": False, "gore": told[1]}, server.plan_mod.RULE), "kept as it is called today")
            view = server.plan_view(self.PATH, fetch=self._carried)
            rows = {g["key"]: g for g in view["groups"]}
            self.assertEqual((rows["scene:Sex"]["choice"], view["plan"]["set"]), (told[0], {"trust": False, "gore": told[1]}))
            self.assertEqual({t["choice"] for t in rows["scene:Sex"]["tags"]}, {"filter"}, "an entry is on or off")

    def test_the_settings_go_with_start(self):
        self._finished()
        self.assertTrue(server.start_film(self.PATH, {"groups": {}, "set": {"silly": False}}, tier="G", arm=lambda: None)[0])
        self.assertEqual((self._item()["tier"], self._item()["plan"]["set"]), ("G", {"silly": False}))
        self.assertEqual(server.build_state()["queue"][0]["plan"]["set"], {"silly": False})

    def test_a_moved_setting_sends_a_paused_film_through_its_scan_again(self):
        plan = {"groups": {}, "tags": {}, "rule": server.plan_mod.RULE}
        self._paused("pass2_queued", plan)
        self.assertTrue(server.start_film(self.PATH, dict(plan, set={"silly": True}), arm=lambda: None)[0])
        self.assertEqual(self._state(), "pass1_queued")

    def test_a_level_picked_in_the_queue_moves_the_settings_in_the_map_too(self):
        for put, tier, says in ((False, "G", True), (True, "PG-13", False), (None, "PG", False)):
            plan = {"groups": {"word:hell": "keep"}, "tags": {"999": "mute"}, "rule": server.plan_mod.RULE}
            self._paused("pass2_queued", plan if put is None else dict(plan, set={"silly": put, "wording": "G"}))
            wl, _why = worklist.load(worklist.list_path(self.d))
            self.assertTrue(server.set_level(wl, self.PATH, tier)[0])
            self.assertEqual(wl["items"][0]["plan"], dict(plan, groups={}), "the rows go where the level has them, a single entry stays")
            made = segmap.load(segmap.map_path(self.d, "fp1"))[0]
            self.assertEqual((made["silly"], made["wording"], made["no_shots"]), (says, tier, tier == "G"))

    def test_a_level_sent_with_start_goes_to_a_started_film_with_its_switches(self):
        """Paused, failed or in line: the scan made at the old level is not rendered under the new one's name."""
        for state in ("pass1_running", "pass2_running", "pass2_queued", "ready_for_pass_2", "awaiting_review", "failed"):
            plan = {"groups": {"word:fuck": "keep"}, "tags": {}, "rule": server.plan_mod.RULE}
            self._paused(state, plan)
            ok, why = server.start_film(self.PATH, {"groups": {}, "rule": server.plan_mod.RULE}, tier="G", arm=lambda: None)
            self.assertTrue(ok, why)
            sm = segmap.load(segmap.map_path(self.d, "fp1"))[0]
            self.assertEqual((self._item()["tier"], self._item()["plan"]["groups"], sm["tier"], sm["state"]), ("G", {}, "G", "pass1_queued"), state)

    def test_the_level_it_was_started_at_sent_again_changes_nothing(self):
        plan = {"groups": {}, "tags": {}, "rule": server.plan_mod.RULE}
        self._paused("pass2_queued", plan)
        self.assertTrue(server.start_film(self.PATH, plan, tier="PG", arm=lambda: None)[0])
        self.assertIn(self._state(), ("pass2_queued", "ready_for_pass_2"))

    def test_a_level_for_a_film_in_line_that_nobody_scanned_yet(self):
        self._queue(decide="needed", plan={"groups": {}, "tags": {}, "rule": server.plan_mod.RULE})
        self.assertTrue(server.start_film(self.PATH, {"groups": {}}, tier="G", arm=lambda: None)[0])
        self.assertEqual(self._item()["tier"], "G")

    def test_a_level_for_a_film_that_is_being_made_is_refused(self):
        self._paused("pass1_queued", {"groups": {}, "tags": {}})
        self._queue(decide="needed", fingerprint="fp1", plan={"groups": {}, "tags": {}}, active=True)
        with self._working_on(self.PATH, "pass1"):
            self.assertEqual(server.start_film(self.PATH, {"groups": {}}, tier="G", arm=lambda: None), (False, "this film is already being made"))
        self.assertEqual(self._item()["tier"], "PG")

    def test_a_level_sent_with_the_first_start_means_nothing(self):
        """Before the first Start the level is the queue's own (the page's menu sets it at once)."""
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
        self.assertIn("press Activate", step["detail"])
        self.assertEqual((st["automation"]["waiting"], st["automation"]["undecided"]), (0, 1))
        self.assertEqual((row["active"], row["cannot"], st["status_line"]), (False, None, ""))

    def test_once_chosen_it_is_ordinary_queued_work(self):
        self._queue(decide="needed", plan={"groups": {}, "tags": {}}, active=True)
        st = server.build_state()
        row = [r for r in st["queue"] if r.get("remote_path") == self.PATH][0]
        self.assertFalse(row["needs_decision"])
        self.assertEqual((st["automation"]["waiting"], st["automation"]["undecided"]), (1, 0))
        step = [s for s in row["pipeline"]["steps"] if s["key"] == "decide"][0]
        self.assertEqual((step["status"], step["detail"]), ("done", "every default kept"))


    def _scenes(self, answers=None, mark="a reader"):
        """A list with two fights and one with a hard rule. `answers`: the reading that is kept of the film "f1"."""
        tags = [dict(self.TAGS[2], tag_id=n, leaf_id=14, root="Non-graphic Violence", mapped_to="violence", type="visual",
                     description=said, start=900 + n, end=905 + n) for n, said in ((7, "A man punches a guard."), (8, "A man punches a guard."), (9, "A man beats a young child."))]

        def kept(tags, lx=None, folder=None, of=None):
            return server.reading.attached(tags, answers, lx) if answers is not None and of == "f1" else None
        for p in (mock.patch.object(server.reading, "MARK", mark), mock.patch.object(server.reading, "kept", side_effect=kept),
                  mock.patch.object(server.reading, "film"), mock.patch.object(server.reading, "read"), mock.patch.object(server.plan_mod, "_graded", return_value="PG")):
            p.start()
            self.addCleanup(p.stop)

        def view(**kw):
            got = server.plan_view(self.PATH, fetch=lambda path, runtime: ({"tags": tags}, {"title": "A Film", "year": 2001, "reason": None}), **kw)
            return [(t["choice"], t.get("open"), t.get("why")) for g in got["groups"] for t in g["tags"]]
        return view

    def test_before_a_film_is_processed_nothing_is_decided_and_nobody_is_asked(self):
        """The counts are the sentences' estimate. What stands under a hard rule is censored whatever comes (2026-12-30)."""
        view = self._scenes({"7": {"stays": "G", "why": "A game."}})
        self._queue(decide="needed")
        self.assertEqual(view(), [("keep", True, None), ("keep", True, None), ("filter", None, None)])
        self.assertEqual(view(tier="G"), [("filter", True, None), ("filter", True, None), ("filter", None, None)])
        server.reading.kept.assert_not_called()
        self._queue(decide="needed", fingerprint="another")
        self.assertEqual(view(), [("keep", True, None), ("keep", True, None), ("filter", None, None)], "a film made before there was a reader has none")
        for nobody in (server.reading.film, server.reading.read):
            nobody.assert_not_called()

    def test_after_it_every_scene_has_what_was_decided_and_why_at_every_level(self):
        view = self._scenes({"7": {"stays": "PG", "why": "A fair fight."}, "8": {"stays": None, "why": "He cannot defend himself."}, "9": {"stays": None, "why": "A child."}})
        self._queue(decide="needed", fingerprint="f1")
        self.assertEqual(view(), [("keep", None, "A fair fight."), ("filter", None, "He cannot defend himself."), ("filter", None, None)])
        self.assertEqual([c for c, _open, _why in view(tier="G")], ["filter"] * 3)
        self.assertEqual({c.kwargs["of"] for c in server.reading.kept.call_args_list}, {"f1"})

    def test_a_finished_edition_without_a_reading_shows_what_was_made(self):
        view = self._scenes({"7": {"stays": "G", "why": "A game."}})
        self._queue(decide="needed", fingerprint="another", tier="PG")
        with mock.patch.object(server.segmap, "load", return_value=({"state": "done"}, "")):
            self.assertEqual(view(), [("keep", None, ""), ("keep", None, ""), ("filter", None, None)])
            self.assertEqual(view(tier="PG-13")[0], ("keep", True, None), "another level is another edition")
        with mock.patch.object(server.segmap, "load", return_value=({"state": "awaiting_review"}, "")):
            self.assertEqual(view()[0], ("keep", True, None))

    def test_with_nobody_to_read_no_reading_is_asked_for(self):
        view = self._scenes({}, mark=None)
        self._queue(decide="needed", fingerprint="f1")
        self.assertEqual(view()[0], ("keep", True, None))
        server.reading.kept.assert_not_called()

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
                self.freed, self.on = [], True

            def armed(self):
                return self.on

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
        # With the engine off nothing begins by itself, but its button is back.
        path = worklist.list_path(self.d)
        wl, _why = worklist.load(path)
        wl["items"][0]["lacks"] = {"file": True}
        worklist.save(wl, path)
        sup.on = False
        server._films_renamed(None, [self.OLD])
        self.assertEqual((len(sup.freed), worklist.load(path)[0]["items"][0].get("lacks")), (1, None))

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



class ReadStepTests(unittest.TestCase):
    def test_the_step_is_in_the_list_only_when_somebody_reads(self):
        """2026-12-30: every film, the finished ones too, would have had a row "Decide scene by scene" with nothing behind it."""
        done = {"steps": [{"key": k, "title": t, "pass": n, "status": "done"} for k, t, n in server.progress.STEPS if k != "read"]}
        for mark, moot in ((None, True), ("a reader", None)):
            with mock.patch.object(server.reading, "MARK", mark), mock.patch.object(server, "_persisted_pipelines", return_value={"/M/A.mkv": done}):
                for path in ("/M/A.mkv", "/M/New.mkv"):
                    steps = {s["key"]: s.get("moot") for s in server._pipeline_view(path, None, False, None)["steps"]}
                    self.assertEqual((steps["read"], steps["vidangel"]), (moot, None), (mark, path))
