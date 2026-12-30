"""The supervisor. Every side effect is injected, so these tests exercise the real ordering and
failure handling without a NAS, a film, or forty minutes of encoding."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import cancel
import progress
import runners
import segmap
import worklist


def _stat(path):
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime)
    except OSError:
        return None


def nobody_on_the_machine(case):
    """No local AI session, whatever this machine is doing. The deploy runs these suites on the
    Ally, and on 2026-12-28 a real session there paused the runners under test: a good commit
    was refused by five of them. A runner's session watcher ends with its test too: a tick()
    called by hand starts one, and left alone it froze the children of the tests after it."""
    for thing, name in ((runners.card, "session_in_use"), (runners, "_http_probe")):
        case.addCleanup(setattr, thing, name, getattr(thing, name))
        setattr(thing, name, lambda *_a, **_k: False)
    real = runners.Supervisor._ensure_ai_watcher
    case.addCleanup(setattr, runners.Supervisor, "_ensure_ai_watcher", real)

    def watched(sup):
        case.addCleanup(sup._stop.set)
        real(sup)
    runners.Supervisor._ensure_ai_watcher = watched


class Harness(unittest.TestCase):
    def setUp(self):
        nobody_on_the_machine(self)
        self.tmp = tempfile.mkdtemp()
        self.maps_dir = os.path.join(self.tmp, "maps")
        os.makedirs(self.maps_dir)
        self.events = []
        self.downloads = []
        self.scans = []
        self.renders = []
        self.uploads = []
        self.leases = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _map(self, fp, state, moments=None):
        sm = segmap.new_map(fp, "%s.mkv" % fp, 100.0, "24000/1001", 3840, 2160)
        sm["media"]["total_frames"] = 2400
        sm["moments"] = moments or []
        sm["state"] = state
        segmap.save(sm, segmap.map_path(self.maps_dir, fp), "2026-09-23T00:00:00Z")
        return sm

    def _queue(self, *specs):
        wl = worklist.new_list()
        for path, fp, tier in specs:
            worklist.add(wl, path, tier)
            wl["items"][-1].update(fingerprint=fp, active=True)
        worklist.save(wl, worklist.list_path(self.tmp), "2026-09-23T00:00:00Z")
        return wl

    def _sup(self, scan=None, render=None, download=True, **kw):
        def _download(path, into, abort=None):
            self.downloads.append(path)
            os.makedirs(into, exist_ok=True)
            local = os.path.join(into, os.path.basename(path))
            with open(local, "w") as f:
                f.write("x" * 1024)
            return True, local, "downloaded"

        def _scan(local, tier, abort=None):
            self.scans.append((local, tier))
            sm = self._map("newfp", "awaiting_review")
            return sm, {"ok": True}

        def _render(local, sm, remote_dir, abort=None):
            self.renders.append((local, sm["fingerprint"], remote_dir))
            return "/out/a {edition-Filtered PG}.mkv", {"ok": True}

        return runners.Supervisor(
            state_dir=self.tmp, scratch=os.path.join(self.tmp, "scratch"),
            download=_download if download else None,
            upload=lambda kind, sm, rep: self.uploads.append(kind),
            scan=scan or _scan, render=render or _render,
            take_lease=kw.pop("take_lease", None) or (
                lambda why: (self.leases.append(("take", why)) or (True, "held"))),
            release_lease=kw.pop("release_lease", None) or (
                lambda why: (self.leases.append(("release", why)) or (True, "freed"))),
            now=lambda: "2026-09-23T00:00:00Z",
            on_event=lambda k, d: self.events.append((k, d)),
            sleep=lambda _s: None, **kw)


class OrderingTests(Harness):
    def test_the_films_go_in_the_order_of_the_list(self):
        self._map("f1", "unscanned")
        self._map("f2", "ready_for_pass_2")
        self._queue(("/Media/a.mkv", "f1", "PG"), ("/Media/b.mkv", "f2", "PG"))
        kind, _d = self._sup().tick()
        self.assertEqual((kind, self.renders), ("pass1", []), "the second is further on; the first is first")
        self.assertEqual(self.scans[0][1], "PG")

    def test_an_idle_queue_does_nothing_and_says_so(self):
        self._map("f1", "awaiting_review")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        self.assertEqual(self._sup().tick(), (None, "idle"))

    def test_the_tier_reaches_the_scan(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "G"))
        self._sup().tick()
        self.assertEqual(self.scans[0][1], "G")


class ActiveTests(Harness):
    """Every film has its own Activate (decided 2026-12-29): the pipeline works on the films that were
    activated and on no other, one after the other, and stopping one leaves the rest alone."""
    A, B, C = "/Media/a.mkv", "/Media/b.mkv", "/Media/c.mkv"

    def _three(self, *active):
        """Three films with their filters chosen, as the page starts them; those named are active."""
        for fp in ("fa", "fb", "fc"):
            self._map(fp, "unscanned")
        wl = self._queue((self.A, "fa", "PG"), (self.B, "fb", "PG"), (self.C, "fc", "PG"))
        for i in wl["items"]:
            i.update(plan={"groups": {}, "tags": {}}, active=i["remote_path"] in active)
        worklist.save(wl, worklist.list_path(self.tmp))

    def _through(self, **kw):
        """A supervisor whose scan leads straight to the render, and what it did, in order."""
        did = []

        def scan(local, tier, plan=None, abort=None):
            did.append("scan " + os.path.basename(local)[0])
            return self._map("f" + os.path.basename(local)[0], "ready_for_pass_2"), {"ok": True}

        def render(local, sm, remote_dir, abort=None):
            did.append("render " + os.path.basename(local)[0])
            return "/out/x.mkv", {"ok": True}
        return self._sup(scan=kw.pop("scan", scan), render=kw.pop("render", render), **kw), did

    def _switch(self, path, on):
        with worklist.LOCK:
            wl, _w = worklist.load(worklist.list_path(self.tmp))
            worklist.switch(wl, path, on)
            worklist.save(wl, worklist.list_path(self.tmp))

    def _active(self):
        return [i["remote_path"] for i in worklist.lined_up(worklist.load(worklist.list_path(self.tmp))[0])]

    def test_only_what_was_activated_is_worked_on_in_the_order_of_the_list(self):
        self._three(self.C, self.A)
        s, did = self._through()
        s.start()
        self.assertTrue(_wait_stopped(s), "with no film active the engine is off")
        self.assertEqual(did, ["scan a", "render a", "scan c", "render c"])
        self.assertEqual(self._active(), [], "a finished film switches itself off")

    def test_a_film_that_is_being_made_is_not_interrupted_by_one_before_it(self):
        self._three(self.B)
        s, did = self._through()
        s.tick()
        self._switch(self.A, True)
        s.tick()
        self.assertEqual(did, ["scan b", "render b"])
        s.tick()
        self.assertEqual(did[2:], ["scan a"])

    def test_nor_by_a_restart_of_the_engine(self):
        self._three(self.B)
        s, did = self._through()
        s.tick()
        self._switch(self.A, True)
        again, did = self._through()
        again.reconcile()
        again.tick()
        self.assertEqual(did, ["render b"])

    def test_a_film_deactivated_in_the_middle_stops_alone_and_goes_on_later(self):
        self._three(self.A, self.B)
        seen = {}

        def scan(local, tier, plan=None, abort=None):
            name = os.path.basename(local)[0]
            if name == "a" and "a" not in seen:
                seen["a"] = s.armed()
                self._switch(self.A, False)
                cancel.cancel(self.A)
                self.assertTrue(abort.is_set())
                return None, {"error": "killed"}
            seen[name] = seen.get(name, 0) + 1
            return self._map("f" + name, "ready_for_pass_2"), {"ok": True}
        s, did = self._through(scan=scan)
        s.start()
        self.assertTrue(_wait_stopped(s))
        self.assertEqual((seen["b"], did), (1, ["render b"]), "the other one was made")
        item = s.load_list()["items"][0]
        self.assertIsNone(item.get("failed"), "stopping is not failing")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")), "its download stays")
        self._switch(self.A, True)
        s.start()
        self.assertTrue(_wait_stopped(s))
        self.assertEqual(did, ["render b", "render a"])

    def test_one_deactivated_before_its_pass_had_a_token_does_not_begin(self):
        """The press lands after the runner chose the film and before there is anything to cancel."""
        for state in ("unscanned", "ready_for_pass_2"):
            self._three(self.A, self.B)
            self._map("fa", state)
            s, did = self._through()
            real = s._take_up

            def pressed(path, real=real):
                took = real(path)
                self._switch(self.A, False)
                return took
            s._take_up = pressed
            s.tick()
            self.assertEqual((did, self.downloads), ([], []), state)
            s, did = self._through()
            real_ready = s.ready

            def earlier(kind=None):
                self._switch(self.B, False)
                return real_ready(kind)
            s.ready = earlier
            self.assertEqual(s.tick(), (None, "switched off"))

    def test_a_failed_film_and_one_set_aside_switch_themselves_off_and_the_next_begins(self):
        self._three(self.A, self.B, self.C)

        def scan(local, tier, plan=None, abort=None):
            return None, {"error": "no sound in it"}
        s, _did = self._through(scan=scan)
        real = s._download
        s._download = lambda p, into, abort=None: (
            (False, p, "not found on the NAS (SIZE refused)") if p == self.B else real(p, into, abort=abort))
        s.start()
        self.assertTrue(_wait_stopped(s))
        items, maps = s.load_list()["items"], s.load_maps()
        self.assertEqual([maps[f]["state"] for f in ("fa", "fb", "fc")], ["failed", "unscanned", "failed"],
                         "a scan that fails for the second time is not begun without end")
        self.assertEqual((self._active(), [i.get("lacks") for i in items]), ([], [None, {"file": True}, None]))

    def test_a_film_there_is_no_room_for_keeps_what_it_lacked(self):
        self._three(self.A)
        s, did = self._through(disk_free=lambda _p: 20.0, remote_size=lambda *_a, **_k: 30 * 1024 ** 3)
        s.tick()
        item = s.load_list()["items"][0]
        self.assertEqual((did, item["active"], item["lacks"]["room"]["size"]), ([], False, 30 * 1024 ** 3))
        self._switch(self.A, True)
        self.assertNotIn("lacks", s.load_list()["items"][0], "activated again it is asked again")

    def _engine_dies_in(self, path, fp, state):
        """What is left on the disk when the engine went down in the middle of this film's pass."""
        s, _did = self._through()
        s.reconcile()
        self.assertTrue(s._take_up(path))
        self._map(fp, state)

    def test_a_film_the_engine_went_down_in_twice_is_set_aside_and_the_next_begins(self):
        """After a restart the active films go on by themselves: one that brings the engine down did so all night."""
        for was, back in (("pass1_running", "pass1_queued"), ("pass2_running", "ready_for_pass_2")):
            self._three(self.A, self.B)
            self._map("fa", back)
            for _ in range(2):
                self._engine_dies_in(self.A, "fa", was)
            s, did = self._through()
            s.reconcile()
            s.start()
            self.assertTrue(_wait_stopped(s))
            self.assertEqual((did, self._active()), (["scan b", "render b"], []), was)
            self.assertEqual(s.load_maps()["fa"]["state"], back, "what was made of it stays")
            said = s.pipeline_for(self.A)["error"]["message"]
            self.assertIn("went down twice in the middle of this film", said)
            self.assertIn("Activate to try again", said)
            again, did = self._through()                      # nor does it begin after one more restart
            again.reconcile()
            again.tick()
            self.assertEqual(did, [], was)
            self._switch(self.A, True)
            again.tick()
            self.assertEqual(did, ["scan a"] if back == "pass1_queued" else ["render a"], "activated it is tried again")

    def test_the_engine_going_down_once_in_a_film_is_no_reason(self):
        self._three(self.A)
        self._engine_dies_in(self.A, "fa", "pass1_running")
        s, did = self._through()
        s.reconcile()
        s.tick()
        self._engine_dies_in(self.A, "fa", "pass2_running")
        s, more = self._through()
        s.reconcile()
        s.tick()
        self.assertEqual((did, more), (["scan a"], ["render a"]), "twice in a row: the scan between them came to its end")

    def _stopped_with_its_helpers(self, sig):
        """A scan in a process of its own, ended as systemd ends the engine: it is told, and once it is gone its
        helpers are killed (KillMode=mixed, asked for here in the engine's own unit)."""
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "deploy", "expurgate.service")) as f:
            self.assertIn("KillMode=mixed\n", f.read())
        self._three(self.A)
        self._map("fa", "unscanned")
        code = """if 1:
            import os, signal, subprocess, sys, time
            sys.path.insert(0, %r)
            import test_runners, runners
            t = test_runners.ActiveTests("_active")
            test_runners.nobody_on_the_machine(t)
            t.tmp, t.maps_dir, t.events, t.downloads, t.leases = %r, %r, [], [], []
            def scan(local, tier, plan=None, abort=None):
                p = subprocess.Popen(["/bin/sleep", "60"])
                open(os.path.join(t.tmp, "busy"), "w").close()
                p.wait()
                return None, {"error": "its helper died"}
            s = t._sup(scan=scan)
            signal.signal(signal.SIGTERM, lambda n, _f: runners.end_by(s, n))
            s.start()
            time.sleep(60)
        """ % (os.path.dirname(os.path.abspath(__file__)), self.tmp, self.maps_dir)
        p = subprocess.Popen([sys.executable, "-W", "ignore", "-c", code], start_new_session=True)
        end = time.time() + 30
        while not os.path.exists(os.path.join(self.tmp, "busy")) and p.poll() is None and time.time() < end:
            time.sleep(0.02)
        p.send_signal(sig)
        self.assertEqual(p.wait(30), -sig, "the signal ends it, as ever")
        os.killpg(p.pid, signal.SIGKILL)
        os.unlink(os.path.join(self.tmp, "busy"))
        return worklist.load(worklist.list_path(self.tmp))[0]["items"][0]

    def test_switching_the_machine_off_in_the_middle_of_a_film_is_no_crash(self):
        """A stop somebody asked for is a restart like any other: the film goes on where it was."""
        for _ in range(3):
            item = self._stopped_with_its_helpers(signal.SIGTERM)
            self.assertEqual((item.get("begun"), item["active"], item.get("failed")), (None, True, None))
            self.assertNotEqual(self._sup().load_maps()["fa"]["state"], "failed", "its helpers went with it")
        self.assertEqual(self._stopped_with_its_helpers(signal.SIGKILL).get("begun"), 1, "killed it still counts")

    def test_nothing_begins_once_the_engine_was_told_to_stop_and_it_never_waits_long(self):
        self._three(self.A)
        s, _did = self._through()
        s._take_up(self.A)
        self.assertTrue(s.put_down())
        try:
            got = []
            t = threading.Thread(target=lambda: got.append(worklist.LOCK.acquire(timeout=0.05)))
            t.start()
            t.join()
            self.assertEqual(got, [False], "no other pass is written down any more")
        finally:
            worklist.LOCK.release()
        s._take_up(self.A)
        held, go = threading.Event(), threading.Event()

        def holder():
            with worklist.LOCK:
                held.set()
                go.wait(10)
        t = threading.Thread(target=holder)
        t.start()
        held.wait(10)
        with mock.patch.object(runners, "STOP_SECONDS", 0.05):
            self.assertFalse(s.put_down(), "a list that is being written stays as it is")
        go.set()
        t.join()
        self.assertEqual(s.load_list()["items"][0]["begun"], 1)

    def test_a_film_left_with_nothing_to_do_is_not_active_with_the_engine_off(self):
        self._three(self.A)
        with worklist.LOCK:
            wl = worklist.load(worklist.list_path(self.tmp))[0]
            wl["items"][0].update(plan=None, decide="none")
            worklist.save(wl, worklist.list_path(self.tmp))
        s, did = self._through()
        s.start()
        self.assertTrue(_wait_stopped(s))
        self.assertEqual((did, self._active()), ([], []))

    def test_a_film_whose_download_is_tried_again_stays_active(self):
        self._three(self.A)
        s, _did = self._through()
        s._download = lambda p, into, abort=None: (False, p, "timed out")
        s.tick()
        self.assertEqual(self._active(), [self.A])


class Pass1Tests(Harness):
    def test_the_source_is_deleted_as_soon_as_the_stage_ends(self):
        """The laptop holds one film at a time, and a 33 GB source cannot sit waiting for a human."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.tick()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))
        self.assertTrue(any(k == "cleanup" for k, _d in self.events))

    def test_the_fingerprint_is_written_back_onto_the_queue_item(self):
        """It is what ties the film to its map from then on; without it the next tick rescans."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        self._sup().tick()
        wl, _w = worklist.load(worklist.list_path(self.tmp))
        self.assertEqual(wl["items"][0]["fingerprint"], "newfp")

    def test_a_failed_scan_records_the_reason_on_the_queue_item(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=lambda local, tier, abort=None: (None, {"error": "container declares 500/21"}))
        kind, detail = s.tick()
        self.assertEqual(kind, "pass1")
        self.assertIn("500/21", detail)
        wl, _w = worklist.load(worklist.list_path(self.tmp))
        self.assertIn("500/21", wl["items"][0]["note"])

    def test_a_scan_or_a_render_that_raised_keeps_its_source_too(self):
        """2026-12-29: only one that RETURNED its failure did. A fault of ours, or a full disk, went
        past every line that keeps the download, and 46 GB came over the network again."""
        def broken(*a, **kw):
            raise OSError(28, "No space left on device")

        local = os.path.join(self.tmp, "scratch", "in", "a.mkv")
        for state, kw in (("unscanned", {"scan": broken}), ("ready_for_pass_2", {"render": broken})):
            self._map("f1", state)
            self._queue(("/Media/a.mkv", "f1", "PG"))
            _kind, detail = self._sup(**kw).tick()
            self.assertIn("is full", detail)
            self.assertTrue(os.path.exists(local), state)
            os.unlink(local)

    def test_a_full_disk_is_the_reason_whatever_the_tool_said(self):
        """2026-12-29: x265 writes half a file on a full disk and says nothing, so the film's page read
        "90 of 1440 frames"; a mux's read like a page of mkvmerge's greetings."""
        def said(*a, **kw):
            return None, {"error": "segment 4: 90 of 1440 frames"}

        def broken(*a, **kw):
            raise OSError(28, "No space left on device")

        for stage, state in (("scan", "unscanned"), ("render", "ready_for_pass_2")):
            for fault in (said, broken):
                self._map("f1", state)
                self._queue(("/Media/a.mkv", "f1", "PG"))
                s = self._sup(disk_free=lambda folder: 0.2, **{stage: fault})
                _kind, detail = s.tick()
                self.assertIn("is full (0.2 GB free)", detail)
                self.assertIn("is full", s.pipeline_for("/Media/a.mkv")["error"]["message"])
                self.assertIn("is full", json.dumps([s.load_list(), s.load_maps()]))
            s = self._sup(disk_free=lambda folder: 99.0, **{stage: said})
            self._map("f1", state)
            self._queue(("/Media/a.mkv", "f1", "PG"))
            self.assertIn("90 of 1440", s.tick()[1])
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(disk_free=lambda folder: 0.2,
                      scan=lambda *a, **kw: (None, {"error": "another cut", "rejected": True}))
        self.assertIn("another cut", s.tick()[1])

    def test_a_failed_scan_keeps_its_source_for_the_retry(self):
        """Live-caught 2026-12-26 on the Ally: a scan failure deleted a 46 GB download, so the retry
        fetched the whole film again. Frames and passes survive a failure — so must the source, and
        transfer.download skips a verified-complete local copy."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=lambda local, tier, abort=None: (None, {"error": "container declares 500/21"}))
        s.tick()
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))

    def test_a_failed_download_does_not_scan(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s._download = lambda p, into, abort=None: (False, os.path.join(into, "a.mkv"),
                                                   "PARTIAL download")
        kind, detail = s.tick()
        self.assertIn("PARTIAL", detail)
        self.assertEqual(self.scans, [])

    def test_the_lease_is_taken_and_always_released(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        self._sup(scan=lambda l, t, abort=None: (None, {"error": "boom"})).tick()
        kinds = [k for k, _w in self.leases]
        self.assertEqual(kinds, ["take", "release"])


class DecideFirstTests(Harness):
    """User-dictated 2026-12-27: "the deciding happens before everything, then all the processing
    happens until it spits out the final file"."""

    PLAN = {"groups": {"word:fuck": "keep"}, "tags": {}}

    def _queue_one(self, plan=None, decide=None):
        self._map("f1", "unscanned")
        wl = self._queue(("/Media/a.mkv", "f1", "PG"))
        wl["items"][0]["plan"], wl["items"][0]["decide"] = plan, decide
        worklist.save(wl, worklist.list_path(self.tmp), "2026-09-23T00:00:00Z")

    def test_a_film_waiting_for_its_choices_is_not_even_downloaded(self):
        self._queue_one(decide="needed")
        s = self._sup()
        s.tick()
        self.assertEqual((self.downloads, self.scans), ([], []))
        left = runners.waiting_on_people(*self._state())
        self.assertEqual(left["decide"], 1)

    def test_the_choices_ride_with_the_scan(self):
        self._queue_one(plan=self.PLAN, decide="needed")
        seen = []

        def scan(local, tier, abort=None, plan=None):
            seen.append(plan)
            return self._map("newfp", "awaiting_review"), {"ok": True}

        self._sup(scan=scan).tick()
        self.assertEqual(seen, [self.PLAN])

    def test_a_film_nobody_asked_vidangel_about_is_scanned_the_way_it_always_was(self):
        """The scan seam is called with a plan only when there is one."""
        self._queue_one()                        # decide: None (lookups off: tests, the CLI)
        self._sup().tick()                       # the harness scan takes no `plan` at all
        self.assertEqual(len(self.scans), 1)

    def test_a_title_vidangel_has_no_filters_for_is_not_scanned(self):
        """The app is VidAngel's experience (filters, then Start; user-dictated 2026-12-27): with
        no list there is nothing to switch and nothing to start. It used to be scanned in full
        and left at a review stop the app no longer has."""
        self._queue_one(decide="none")
        s = self._sup()
        s.tick()
        self.assertEqual(self.scans, [])
        wl, _why = worklist.load(worklist.list_path(self.tmp))
        self.assertEqual(runners.waiting_on_people(wl, {})["unavailable"], 1)
        self.assertEqual(worklist.next_work(wl, {}), (None, None))

    def test_a_film_decided_up_front_keeps_its_source_and_renders_next(self):
        """No review stop: the scan leaves it ready, the download is still on disk, and the very
        next unit of work is its render — not a second download."""
        self._queue_one(plan=self.PLAN, decide="needed")

        def scan(local, tier, abort=None, plan=None):
            return self._map("newfp", "ready_for_pass_2"), {"ok": True}

        s = self._sup(scan=scan)
        s.tick()
        local = os.path.join(self.tmp, "scratch", "in", "a.mkv")
        self.assertTrue(os.path.exists(local), "the source is what the render needs next")
        s.tick()
        self.assertEqual(len(self.renders), 1)
        # Rendered from the copy already here: the render's own download step is handed the same
        # path, and transfer.download answers "already downloaded" for a verified local copy.
        self.assertEqual(self.renders[0][:2], (local, "newfp"))

    def test_a_file_that_is_the_wrong_version_is_not_kept(self):
        """It will be refused again however often it is retried: 40 GB kept for nothing."""
        self._queue_one(plan=self.PLAN, decide="needed")

        def scan(local, tier, abort=None, plan=None):
            return None, {"error": "this file is a different cut from the one VidAngel's "
                                   "timestamps were made for", "rejected": "vidangel"}

        kind, detail = self._sup(scan=scan).tick()
        self.assertIn("different cut", detail)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))
        wl, _w = worklist.load(worklist.list_path(self.tmp))
        self.assertIn("different cut", wl["items"][0]["note"])

    def _state(self):
        wl, _w = worklist.load(worklist.list_path(self.tmp))
        maps = {}
        for name in os.listdir(self.maps_dir):
            sm, _why = segmap.load(os.path.join(self.maps_dir, name))
            if sm:
                maps[sm["fingerprint"]] = sm
        return wl, maps


class PipelineRecordTests(Harness):
    def test_a_scan_leaves_a_live_record_the_app_can_draw(self):
        """2026-10-06, "I want to see what's happening": the step a film reached and how long each
        took are kept on disk beside the work list, not only in an event log."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.tick()
        p = s.pipeline_for("/Media/a.mkv")
        steps = dict((x["key"], x["status"]) for x in p["steps"])
        self.assertEqual(steps["download"], "done")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "pipelines.json")))

    def _already_here(self, s):
        def download(path, into, abort=None):
            os.makedirs(into, exist_ok=True)
            local = os.path.join(into, os.path.basename(path))
            with open(local, "w") as f:
                f.write("x" * 1024)
            return True, local, ("already downloaded: 1024 bytes (size and 8 sampled ranges "
                                 "verified)")
        s._download = download
        return s

    def test_a_film_already_on_this_disk_is_not_a_download_of_no_seconds(self):
        """Live-caught 2026-12-28 on Pulp Fiction: the pipeline was switched off and on again
        during its scan, the film was still on the disk, and its finished page read "Download
        0.4 s" and "Fetch for render 0.7 s" for a 46 GB film. The same reading Adam called a
        bug on 2026-10-07 ("why was the nudity check zero seconds"): a step that found its
        work done carries the reused mark and no time."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._already_here(self._sup())
        s.tick()
        step = dict((x["key"], x) for x in s.pipeline_for("/Media/a.mkv")["steps"])["download"]
        self.assertEqual(step["status"], "done")
        self.assertTrue(step.get("reused"))
        self.assertNotIn("seconds", step)
        self.assertIn("already on this disk", step["detail"])

    def test_a_film_that_was_downloaded_keeps_its_time(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.tick()
        step = dict((x["key"], x) for x in s.pipeline_for("/Media/a.mkv")["steps"])["download"]
        self.assertFalse(step.get("reused"))
        self.assertIn("seconds", step)

    def test_the_renders_own_fetch_says_the_same(self):
        self._map("f1", "ready_for_pass_2")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._already_here(self._sup())
        s.tick()
        step = dict((x["key"], x) for x in s.pipeline_for("/Media/a.mkv")["steps"])["fetch"]
        self.assertTrue(step.get("reused"), step)
        self.assertNotIn("seconds", step)
        # In a film that runs straight through, the file the render finds here was downloaded
        # minutes ago by THIS run's Download step: the line must not call that an earlier run.
        self.assertIn("already on this disk", step["detail"])
        self.assertNotIn("earlier run", step["detail"])

    def test_a_failed_scan_is_recorded_on_the_film(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=lambda l, t, abort=None: (None, {"error": "worker exited 1"}))
        s.tick()
        self.assertIn("worker exited 1", s.pipeline_for("/Media/a.mkv")["error"]["message"])


class DisarmTests(Harness):
    def test_deactivate_gives_the_lease_back_before_the_pass_ends(self):
        """Visionary yields only while Expurgate is activated (user-dictated 2026-10-06); a pass
        that runs on after Deactivate must not hold it off."""
        seen = {}

        def scan(local, tier, abort=None):
            seen["armed_before"] = s.armed()
            s.disarm()
            seen["leases_at_disarm"] = [k for k, _w in self.leases]
            return None, {"error": "stopped"}

        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=scan, lease_renew_seconds=60)
        s._thread = type("T", (), {"is_alive": lambda self: True})()
        s.tick()
        self.assertTrue(seen["armed_before"])
        self.assertEqual(seen["leases_at_disarm"], ["take", "release"])
        self.assertFalse(s.armed())

    def test_a_disarmed_supervisor_takes_no_new_lease(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=lambda l, t, abort=None: (None, {"error": "boom"}))
        s.disarm()
        s.tick()
        self.assertNotIn("take", [k for k, _w in self.leases])


class SettingsLeaseTests(Harness):
    """"Pause Visionary while working" (Settings, 2026-10-06) is read at every take, so it reaches a
    running supervisor without a relaunch, and flipping it acts on the pass in flight at once."""

    def setUp(self):
        super(SettingsLeaseTests, self).setUp()
        import settings
        self._real_state = settings.STATE_DIR
        settings.STATE_DIR = self.tmp          # never the live ~/.expurgate

    def tearDown(self):
        import settings
        settings.STATE_DIR = self._real_state
        if getattr(self, "_real_running", None):
            self._real_running[0].running = self._real_running[1]
        super(SettingsLeaseTests, self).tearDown()

    def _pin_running(self, visionary, value):
        """Never the live machine's answer: whether Visionary happens to be running here must not
        decide a test (the take now asks visionary.running() first)."""
        self._real_running = (visionary, visionary.running)
        visionary.running = lambda *a, **k: value

    def test_switched_off_the_take_never_reaches_visionary(self):
        import settings
        import visionary
        settings.set_settings({"yield_to_visionary": False})
        self._pin_running(visionary, True)
        real, calls = visionary.take, []
        visionary.take = lambda *a, **k: calls.append(a) or (True, "held for 900s")
        try:
            take, _release = runners.settings_lease_pair()
            ok, detail = take("Pass 1 on a.mkv")
        finally:
            visionary.take = real
        self.assertEqual((ok, calls), (True, []))
        self.assertIn("disabled in Settings", detail)

    def test_switched_on_the_take_asks_visionary(self):
        import visionary
        self._pin_running(visionary, True)
        real, calls = visionary.take, []
        visionary.take = lambda *a, **k: calls.append(a) or (True, "held for 900s")
        try:
            take, _release = runners.settings_lease_pair()
            self.assertEqual(take("Pass 1 on a.mkv"), (True, "held for 900s"))
        finally:
            visionary.take = real
        self.assertEqual(len(calls), 1)

    def test_release_now_and_lease_now_act_only_on_a_pass_in_flight(self):
        s = self._sup()
        self.assertFalse(s.release_now("off"))
        self.assertFalse(s.lease_now())
        s._lease_active, s._lease_why = True, "Pass 1 on a.mkv"
        self.assertTrue(s.release_now("Pause Visionary switched off in Settings"))
        self.assertTrue(s.lease_now())
        self.assertEqual([k for k, _w in self.leases], ["release", "take"])
        self.assertEqual(self.leases[-1][1], "Pass 1 on a.mkv")

    def test_switched_off_during_the_first_take_still_releases_it(self):
        """Review 2026-10-06: release_now saw no pass yet and returned, and the take then landed."""
        import threading
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s, flips = None, []

        def take(why):
            t = threading.Thread(target=lambda: flips.append(s.release_now("switched off")))
            t.start()
            flips.append(t)
            self.leases.append(("take", why))
            return True, "held for 900s"

        def scan(local, tier, abort=None):
            # THE PASS IS STILL RUNNING WHEN THE SWITCH-OFF LANDS, as a real one is (a scan takes
            # an hour). The stand-in used to end at once, so which came first, the switch-off or
            # the pass's own last release, was up to the scheduler: live-caught 2026-12-27 on the
            # Ally, where the pass won, the lease read ("release", "Pass 1 finished") alone and
            # the deploy put the old code back over a test that had raced itself.
            flips[0].join(5)
            return self._map("newfp", "awaiting_review"), {"ok": True}
        s = self._sup(scan=scan, take_lease=take,
                      release_lease=lambda why: (self.leases.append(("release", why)) or (True, "freed")),
                      lease_renew_seconds=0)
        s.tick()
        flips[0].join(5)
        kinds = [(k, w) for k, w in self.leases]
        self.assertEqual(kinds[0][0], "take")
        self.assertEqual(flips[1], True)             # it found the pass's lease and gave it back
        self.assertIn(("release", "switched off"), kinds)
        self.assertLess(kinds.index(("take", kinds[0][1])), kinds.index(("release", "switched off")))

    def test_a_settings_take_can_never_follow_the_final_release(self):
        """Review 2026-10-06: a take straddling the pass's end left Visionary held for a whole TTL."""
        import threading
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s, late = None, []

        def release(why):
            if why == "Pass 1 finished":
                t = threading.Thread(target=lambda: late.append(s.lease_now()))
                t.start()
                late.append(t)
            self.leases.append(("release", why))
            return True, "freed"
        s = self._sup(release_lease=release, lease_renew_seconds=0)
        s.tick()
        late[0].join(5)
        self.assertEqual(self.leases[-1], ("release", "Pass 1 finished"))
        self.assertIs(late[1], False)


def _wait_stopped(sup, seconds=5.0):
    import time as _t
    end = _t.time() + seconds
    while sup.running() and _t.time() < end:
        _t.sleep(0.01)
    return not sup.running()


class AutoStopTests(Harness):
    """User-dictated 2026-10-07: "once everything is done being processed in the pipeline that can be
    processed mechanically, the activate needs to deactivate automatically"."""

    def test_a_queue_left_only_to_people_switches_it_off(self):
        self._map("f1", "awaiting_review")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        self.assertTrue(s.start())
        self.assertTrue(_wait_stopped(s), "an armed runner with nothing mechanical to do must stop")
        self.assertFalse(s.armed())
        self.assertTrue(s.stopped_because["auto"])
        left = [d for k, d in self.events if k == "auto_deactivated"][0]["left"]
        self.assertEqual(left, {"review": 1, "mask_qc": 0, "failed": 0, "stuck": 0, "decide": 0,
                                "unavailable": 0})

    def test_it_does_the_mechanical_work_first(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.start()
        self.assertTrue(_wait_stopped(s))
        self.assertEqual(len(self.scans), 1, "the scan runs, THEN it switches off")

    def test_work_that_arrives_after_the_idle_tick_keeps_it_on(self):
        """A review sent to render between the tick and the decision is new work."""
        import threading
        self._map("f1", "ready_for_pass_2")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        self.assertFalse(s._finish_if_drained(threading.current_thread()))
        self.assertFalse(s._stop.is_set())

    def test_activate_after_it_switched_off_starts_afresh(self):
        self._map("f1", "awaiting_review")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.start()
        self.assertTrue(_wait_stopped(s))
        self._map("f2", "unscanned")
        wl = s.load_list()
        worklist.add(wl, "/Media/b.mkv", "PG")
        wl["items"][-1].update(fingerprint="f2", active=True)
        s.save_list(wl)
        self.assertTrue(s.start())
        self.assertTrue(_wait_stopped(s))
        self.assertEqual(len(self.scans), 1)
        self.assertIsNotNone(s.stopped_because)

    def test_a_queue_that_cannot_be_read_does_not_end_the_pipeline(self):
        """What stands before tick's own try ended the thread without a word (bug read 2026-12-29)."""
        import sys
        from unittest import mock
        for where in ("tick", "_finish_if_drained"):
            with self.subTest(where=where), mock.patch.object(runners, "IDLE_SECONDS", 0.01):
                del self.scans[:], self.events[:]
                self._map("f1", "unscanned")
                self._queue(("/Media/a.mkv", "f1", "PG"))
                s = self._sup()
                read, seen = s.load_list, []

                def load_list():
                    if sys._getframe(1).f_code.co_name == where and not seen:
                        seen.append(1)
                        raise OSError(5, "Input/output error")
                    return read()
                s.load_list = load_list
                self.assertTrue(s.start())
                self.assertTrue(_wait_stopped(s))
                self.assertTrue(seen)
                self.assertTrue((s.stopped_because or {}).get("auto"), "it went off by itself, finished")
                self.assertEqual(len(self.scans), 1)

    def test_activate_while_stopping_gives_every_film_its_tries_back(self):
        """A fresh start did; one pressed while the last step was ending kept the counts."""
        s = self._sup()
        s._thread = type("_Alive", (), {"is_alive": lambda self: True})()
        s._stop.set()
        s._dl_fails["/Media/a.mkv"] = s._ul_fails["/Media/b.mkv"] = 2
        self.assertTrue(s.start())
        self.assertEqual((s._dl_fails, s._ul_fails), ({}, {}))

    def test_activate_while_stopping_rearms_the_running_worker(self):
        """Deactivate, then Activate before the step finished: it used to be ignored."""
        s = self._sup()

        class _Alive(object):
            def is_alive(self):
                return True
        s._thread = _Alive()
        s._stop.set()
        self.assertTrue(s.start())
        self.assertFalse(s._stop.is_set())
        self.assertTrue(s.armed())

    def test_a_rearm_mid_pass_takes_the_lease_back_and_keeps_it(self):
        s = self._sup(lease_renew_seconds=3600)
        s._lease_active, s._lease_why = True, "Pass 1 on a.mkv"
        s._rearm_lease()
        self.assertEqual(self.leases[-1], ("take", "Pass 1 on a.mkv"))
        self.assertIsNotNone(s._lease_stop, "and a renewer keeps it")
        s._end_lease("Pass 1 finished")
        self.assertIsNone(s._lease_stop)
        self.assertEqual(self.leases[-1], ("release", "Pass 1 finished"))

    def test_what_is_left_for_people_is_counted(self):
        wl = worklist.new_list()
        for path, fp in (("/a", "f1"), ("/b", "f2"), ("/c", None)):
            worklist.add(wl, path, "PG")
            wl["items"][-1]["fingerprint"] = fp
        wl["items"][2]["failed"] = "extract failed"
        maps = {"f1": {"state": "awaiting_review"}, "f2": {"state": "awaiting_mask_qc"}}
        wl["items"].append(dict(worklist.new_item("/Media/Undecided (2001).mkv"), decide="needed"))
        self.assertEqual(runners.waiting_on_people(wl, maps)["decide"], 1)
        wl["items"].pop()
        self.assertEqual(runners.waiting_on_people(wl, maps),
                         {"review": 1, "mask_qc": 1, "failed": 1, "stuck": 0, "decide": 0,
                          "unavailable": 0})
        self.assertEqual(runners.waiting_on_people(wl, maps, {"/a": "x"})["stuck"], 1)

    def test_a_reopened_film_goes_back_to_review_and_it_switches_off(self):
        """Review 2026-10-07: a film sent to render then reopened was refused every five seconds,
        keeping the pipeline armed (and Visionary paused) forever."""
        m = segmap.new_moment("m0", "nudity", "X", 0, 10, 0, bucket="review")   # undecided, gating
        self._map("f1", "ready_for_pass_2", moments=[m])
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.start()
        self.assertTrue(_wait_stopped(s))
        sm, _w = segmap.load(segmap.map_path(self.maps_dir, "f1"))
        self.assertEqual(sm["state"], "awaiting_review")
        self.assertIn("sent back", sm["state_detail"])
        self.assertEqual(self.renders, [])

    def test_a_download_that_keeps_failing_is_parked_and_it_switches_off(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s._download = lambda p, into, abort=None: (False, os.path.join(into, "a.mkv"), "550 not found")
        s.start()
        self.assertTrue(_wait_stopped(s))
        self.assertIn("/Media/a.mkv", s.parked())
        self.assertIn("550 not found", s.parked()["/Media/a.mkv"])
        takes = [k for k, _w in self.leases if k == "take"]
        self.assertEqual(len(takes), runners.DOWNLOAD_ATTEMPTS, "no endless lease churn")
        pipe = s.pipeline_for("/Media/a.mkv")
        self.assertIn("Activate to try again", pipe["error"]["message"])

    def test_activate_retries_a_parked_film(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s._parked["/Media/a.mkv"] = "download failed 3 times"
        self.assertEqual(s.tick(), (None, "idle"))
        s.start()
        self.assertTrue(_wait_stopped(s))
        self.assertEqual(len(self.scans), 1)

    def test_a_pass_that_started_disarmed_is_leased_when_reactivated(self):
        """Review 2026-10-07: Deactivate landing before _lease() left a re-armed pass unleased."""
        s = self._sup(lease_renew_seconds=3600)
        s._stop.set()
        s._lease("Pass 1 on a.mkv")                    # disarmed: takes nothing...
        self.assertEqual(self.leases, [])
        self.assertTrue(s._lease_active)               # ...but records the pass
        s._stop.clear()
        s._rearm_lease()
        self.assertEqual(self.leases, [("take", "Pass 1 on a.mkv")])
        s._end_lease("Pass 1 finished")

    def test_a_deactivate_overtaken_by_an_activate_releases_nothing(self):
        s = self._sup(lease_renew_seconds=3600)
        s._lease_active, s._lease_why = True, "Pass 1 on a.mkv"
        real_set = s._stop.set

        def set_then_reactivated():
            real_set()
            s._stop.clear()                            # an Activate re-armed in between
        s._stop.set = set_then_reactivated
        s.disarm()
        self.assertNotIn("release", [k for k, _w in self.leases])


class CrashRecordTests(Harness):
    def test_a_crash_is_marked_on_the_step_it_died_in(self):
        """Drive (2011), 2026-10-07: the timeline kept saying "running" after the scan had died."""
        import progress

        def scan(local, tier, abort=None):
            progress.step("detect", total=100, unit="frames")
            raise ModuleNotFoundError("No module named 'numpy'")
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=scan)
        s.tick()
        p = s.pipeline_for("/Media/a.mkv")
        detect = [x for x in p["steps"] if x["key"] == "detect"][0]
        self.assertEqual(detect["status"], "failed")
        self.assertIn("numpy", p["error"]["message"])


class Pass2Tests(Harness):
    def _ready_map(self, fp="f1"):
        m = {"id": "m0", "category": "nudity", "label": "X", "start_frame": 10, "end_frame": 20,
             "shot_id": 0, "severity": 4, "bucket": "review", "decision": "black_box"}
        return self._map(fp, "ready_for_pass_2", [m])

    def test_a_ready_film_renders_into_its_originals_directory(self):
        """Plex groups editions by location, so the filtered copy has to land beside the original."""
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        kind, detail = self._sup().tick()
        self.assertEqual(kind, "pass2")
        self.assertIn("rendered", detail)
        self.assertEqual(self.renders[0][2], "/Media/Movies")

    def test_an_unready_film_is_refused_before_anything_is_downloaded(self):
        m = {"id": "m0", "category": "nudity", "label": "X", "start_frame": 10, "end_frame": 20,
             "shot_id": 0, "severity": 4, "bucket": "review", "decision": "pending"}
        self._map("f1", "ready_for_pass_2", [m])
        self._queue(("/Media/a.mkv", "f1", "PG"))
        kind, detail = self._sup().tick()
        self.assertIn("not ready", detail)
        self.assertEqual(self.downloads, [])

    def test_a_film_whose_map_vanished_is_rescanned_rather_than_stalling(self):
        """No map means no state, and no state means unscanned — which is the right answer: the map
        is the only record, so if it is gone the film has effectively not been scanned."""
        self._queue(("/Media/a.mkv", "f1", "PG"))
        self._map("f1", "ready_for_pass_2")
        s = self._sup()
        os.unlink(segmap.map_path(self.maps_dir, "f1"))
        self.assertEqual(s.tick()[0], "pass1")

    def test_pass2_with_no_map_reports_rather_than_crashing(self):
        """Reachable if the map is deleted between the state read and the render — a race, but the
        handler must not raise into the worker thread.

        The kind is None because NOTHING WAS DONE, and that is what makes _loop sleep: a truthy kind
        on a path that did no work is how a stuck film span the supervisor thread at ~60 ticks/second,
        re-parsing every segment map on each one."""
        item = {"remote_path": "/Media/a.mkv", "fingerprint": "gone", "tier": "PG"}
        kind, detail = self._sup()._run_pass2(item, {})
        self.assertIsNone(kind)
        self.assertIn("no segment map", detail)
        self.assertEqual(self.downloads, [])

    def test_an_unreviewed_film_is_not_reported_as_work(self):
        """Same reason: `not ready` is not a unit of work, and saying it was spun the thread."""
        m = {"id": "m0", "category": "nudity", "label": "X", "start_frame": 10, "end_frame": 20,
             "shot_id": 0, "severity": 4, "bucket": "review", "decision": "pending"}
        sm = self._map("f1", "ready_for_pass_2", [m])
        item = {"remote_path": "/Media/Movies/a.mkv", "fingerprint": "f1", "tier": "PG"}
        kind, detail = self._sup()._run_pass2(item, {"f1": sm})
        self.assertIsNone(kind, detail)
        self.assertIn("not ready", detail)
        self.assertEqual(self.downloads, [])

    def test_the_source_is_deleted_after_a_render_too(self):
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        self._sup().tick()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))

    def _rendered(self, report, extra=()):
        """A supervisor whose render leaves an edition, its note, its sound and the small files
        a second render starts from, and returns `report`."""
        folder = os.path.join(self.tmp, "scratch", "pass2", "f1")
        out = os.path.join(folder, "a {edition-Filtered PG}.mkv")
        names = ["audio.eac3", "keyframes.json", "rpu.bin", "rpu.json"] + list(extra)

        def render(source, sm, remote, abort=None):
            os.makedirs(os.path.join(folder, "captions"), exist_ok=True)
            for p in [out, out + ".verified.json"] + [os.path.join(folder, n) for n in names]:
                with open(p, "w") as f:
                    f.write("x" * 100)
            return (out if report is not None and not report.get("error") else None), report
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        s = self._sup()
        s._render = render
        s.tick()
        return folder, out

    def test_an_uploaded_edition_does_not_stay_in_scratch(self):
        """Live-caught 2026-12-27 on the Ally: 37.6 GB of Drive stayed after its upload and the
        next film was refused for room."""
        folder, out = self._rendered({"stages": {"upload": {"remote": "/Media/Movies/a {edition-Filtered PG}.mkv"}}})
        self.assertEqual(sorted(os.listdir(folder)), ["captions", "keyframes.json", "rpu.bin", "rpu.json"])
        freed = [d for k, d in self.events if k == "cleanup" and d.get("path") == out]
        self.assertEqual([d["freed_bytes"] for d in freed], [300])

    def test_an_edition_that_was_not_uploaded_is_the_only_copy_and_stays(self):
        for report in ({"stages": {}}, {"stages": {"upload": {}}}, {"stages": {"upload": {"remote": ""}}}, {}):
            self.setUp()
            folder, out = self._rendered(report)
            self.assertTrue(os.path.exists(out), report)
            self.assertTrue(os.path.exists(out + ".verified.json"), report)
            self.assertTrue(os.path.exists(os.path.join(folder, "audio.eac3")), report)

    def test_a_failed_render_keeps_everything_it_made(self):
        folder, out = self._rendered({"error": "upload failed: NAS busy", "output": "x",
                                      "stages": {"upload": {"remote": "/Media/Movies/a.mkv"}}})
        self.assertTrue(os.path.exists(out))
        self.assertTrue(os.path.exists(os.path.join(folder, "audio.eac3")))

    def test_what_goes_is_named_by_one_pure_rule(self):
        ok = {"stages": {"upload": {"remote": "/r/a.mkv"}}}
        import soundfill
        self.assertEqual(runners.render_leftovers("/s/p/f1/a.mkv", ok),
                         ["/s/p/f1/a.mkv", "/s/p/f1/a.mkv.verified.json", "/s/p/f1/audio.eac3"]
                         + ["/s/p/f1/fill/" + n for n in soundfill.WORK_FILES])
        for out, report in ((None, ok), ("", ok), ("/s/a.mkv", None), ("/s/a.mkv", {"stages": None})):
            self.assertEqual(runners.render_leftovers(out, report), [], (out, report))

    def test_the_names_are_the_renders_own(self):
        import inspect
        import pass2
        self.assertEqual(runners.RENDER_VERIFIED, pass2.VERIFIED_SUFFIX)
        self.assertIn('os.path.join(out_dir, "%s")' % runners.RENDER_SOUND, inspect.getsource(pass2.run))

    def test_a_file_that_will_not_go_never_fails_the_film(self):
        real = os.unlink

        def stuck(p, *a, **k):
            if p.endswith(".mkv"):
                raise OSError("busy")
            return real(p, *a, **k)
        os.unlink = stuck
        try:
            folder, out = self._rendered({"stages": {"upload": {"remote": "/Media/Movies/a.mkv"}}})
        finally:
            os.unlink = real
        self.assertTrue(os.path.exists(out))
        self.assertIn("pass2_done", [k for k, _d in self.events])
        self.assertTrue([d for k, d in self.events if k == "cleanup_failed" and "busy" in d["error"]])
        sm, _ = segmap.load(segmap.map_path(self.maps_dir, "f1"))
        self.assertEqual(sm["state"], "done")

    def test_a_failed_render_keeps_its_source_for_the_retry(self):
        """Same reasoning as Pass 1's failed scan (2026-12-26): a failed render's source used to be
        deleted too, so the retry re-downloaded the whole film for want of a 46 GB file."""
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        s = self._sup()
        s._render = lambda source, sm, remote, abort=None: (None, {"error": "refused: frame mismatch"})
        s.tick()
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))


class OutdatedMapTests(Pass2Tests):
    """A film that waits for its render, and what its scan was made from is no longer what there is (a
    deploy, another word list). It used to be rendered as it lay there (scanmade.py, 2026-12-29)."""

    def test_it_goes_through_its_scan_again_and_is_rendered_then(self):
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        asked = []

        def outdated(sm):
            asked.append(sm["fingerprint"])
            return "the engine has changed since" if len(asked) == 1 else ""

        def scan(local, tier, abort=None):
            self.scans.append((local, tier))
            return self._ready_map(), {"ok": True}
        s = self._sup(scan=scan, outdated=outdated)
        kind, detail = s.tick()
        self.assertEqual(kind, "pass1")
        self.assertIn("the engine has changed since", detail)
        self.assertEqual((self.renders, self.downloads), ([], []))
        self.assertEqual(s.load_maps()["f1"]["state"], "pass1_queued")
        self.assertIn("the engine has changed since", s.load_maps()["f1"]["state_detail"])
        s.tick()
        self.assertEqual(len(self.scans), 1)
        s.tick()
        self.assertEqual(len(self.renders), 1)

    def test_one_stopped_in_its_render_is_asked_too(self):
        self._map("f1", "pass2_queued", [{"id": "m0", "category": "nudity", "label": "X", "start_frame": 10,
                                          "end_frame": 20, "shot_id": 0, "severity": 4, "bucket": "review",
                                          "decision": "blackout"}])
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        s = self._sup(outdated=lambda sm: "the word list has changed since")
        self.assertEqual(s.tick()[0], "pass1")
        self.assertEqual(s.load_maps()["f1"]["state"], "pass1_queued")
        self.assertEqual(self.renders, [])

    def test_a_map_that_is_up_to_date_is_rendered(self):
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        self.assertEqual(self._sup(outdated=lambda sm: "").tick()[0], "pass2")
        self.assertEqual(len(self.renders), 1)


class RenamedOnTheNasTests(Pass2Tests):
    """Magnet renamed the film's file after it was queued (renames.py). The film keeps the name
    it was queued under; everything that reaches the NAS goes where the file is now. Found
    2026-12-27: Drive (2011) had been renamed three days earlier and was parked as "not found"."""

    OLD = "/MediaVolume3/Movies/Drive (2011)/Drive (2011) [2160p HEVC].mkv"
    NEW = "/MediaVolume3/Movies/Drive (2011)/Drive (2011) [2160p HDR10 DV HEVC].mkv"

    def _renamed(self, fp, to=None):
        wl = self._queue((self.OLD, fp, "PG"))
        wl["items"][0]["nas_path"] = to or self.NEW
        worklist.save(wl, worklist.list_path(self.tmp), "2026-09-23T00:00:00Z")

    def _sup_named(self, **kw):
        s = self._sup(**kw)

        def download(path, into, abort=None, local_name=None):
            self.downloads.append((path, local_name))
            os.makedirs(into, exist_ok=True)
            local = os.path.join(into, local_name or os.path.basename(path))
            with open(local, "w") as f:
                f.write("x" * 1024)
            return True, local, "downloaded"
        s._download = download
        return s

    def test_the_scan_downloads_the_renamed_file_under_the_queued_name(self):
        self._map("f1", "unscanned")
        self._renamed("f1")
        s = self._sup_named()
        kind, _detail = s.tick()
        self.assertEqual(kind, "pass1")
        self.assertEqual(self.downloads, [(self.NEW, os.path.basename(self.OLD))])
        # the scan is handed the local copy, which still has the film's own name
        self.assertEqual(os.path.basename(self.scans[0][0]), os.path.basename(self.OLD))

    def test_a_film_nobody_renamed_is_downloaded_exactly_as_before(self):
        """No extra argument: every download function written before this still fits."""
        self._map("f1", "unscanned")
        self._queue((self.OLD, "f1", "PG"))
        self._sup().tick()
        self.assertEqual(self.downloads, [self.OLD])

    def test_the_edition_lands_beside_the_file_where_it_is_now(self):
        self._ready_map()
        self._renamed("f1", "/MediaVolume3/movies-automated/Drive (2011)/Drive (2011) [x].mkv")
        kind, _detail = self._sup_named().tick()
        self.assertEqual(kind, "pass2")
        self.assertEqual(self.renders[0][2], "/MediaVolume3/movies-automated/Drive (2011)")
        self.assertEqual(os.path.basename(self.renders[0][0]), os.path.basename(self.OLD))

    def test_the_edition_is_named_after_the_file_as_it_is_called_today(self):
        """2026-12-27: Drive's first edition said "[2160p HEVC]" beside an original that by then
        said "[2160p HDR10 DV HEVC]". The render reads the name from the map."""
        self._ready_map()
        self._renamed("f1")
        seen = []
        s = self._sup_named(render=lambda local, sm, remote, abort=None: (
            seen.append(sm.get("nas_name")) or ("/out/x.mkv", {"ok": True})))
        s.tick()
        self.assertEqual(seen, [os.path.basename(self.NEW)])
        saved = segmap.load(segmap.map_path(os.path.join(self.tmp, "maps"), "f1"))[0]
        self.assertEqual(saved["nas_name"], os.path.basename(self.NEW), "pass2 loads the map")

    def test_a_film_nobody_renamed_is_named_after_its_own_name(self):
        self._ready_map()
        self._queue((self.OLD, "f1", "PG"))
        seen = []
        self._sup(render=lambda local, sm, remote, abort=None: (
            seen.append(sm.get("nas_name")) or ("/out/x.mkv", {"ok": True}))).tick()
        self.assertEqual(seen, [os.path.basename(self.OLD)])

    def test_a_rename_during_the_download_still_decides_where_the_edition_goes(self):
        """The item a pass starts with is a copy from before it began."""
        self._ready_map()
        self._queue((self.OLD, "f1", "PG"))
        s = self._sup()
        plain = s._download

        def download(path, into, abort=None):
            got = plain(path, into, abort=abort)
            self._renamed("f1", "/MediaVolume2/Movies/Drive (2011)/d.mkv")   # it lands meanwhile
            return got
        s._download = download
        s.tick()
        self.assertEqual(self.renders[0][2], "/MediaVolume2/Movies/Drive (2011)")

    def test_a_miss_that_the_record_explains_does_not_count_against_the_film(self):
        self._map("f1", "unscanned")
        self._queue((self.OLD, "f1", "PG"))
        asked = []

        def refresh(path):
            asked.append(path)
            self._renamed("f1")                     # the record had the line
            return True
        s = self._sup_named(refresh=refresh)
        found = s._download
        tries = []

        def download(path, into, abort=None, local_name=None):
            tries.append(path)
            if path == self.OLD:
                return False, os.path.join(into, os.path.basename(path)), \
                    "not found on the NAS (SIZE refused) \u2014 kept 0 bytes"
            return found(path, into, abort=abort, local_name=local_name)
        s._download = download
        kind, detail = s.tick()
        self.assertIsNone(kind)
        self.assertIn("renamed on the NAS", detail)
        self.assertEqual(asked, [self.OLD])
        self.assertEqual(s._dl_fails, {})
        self.assertEqual(s.parked(), {})
        kind, _detail = s.tick()                    # and the next turn finds it
        self.assertEqual(kind, "pass1")
        self.assertEqual(tries, [self.OLD, self.NEW])

    def test_a_miss_the_record_does_not_explain_counts_as_it_always_did(self):
        self._map("f1", "unscanned")
        self._queue((self.OLD, "f1", "PG"))
        s = self._sup(refresh=lambda path: False)
        s._download = lambda p, into, abort=None: (False, os.path.join(into, "a.mkv"), "550")
        s.tick()
        self.assertEqual(s._dl_fails, {self.OLD: 1})

    def test_a_refresh_that_fails_is_only_a_failed_download(self):
        self._map("f1", "unscanned")
        self._queue((self.OLD, "f1", "PG"))

        def refresh(path):
            raise OSError("the NAS is down")
        s = self._sup(refresh=refresh)
        s._download = lambda p, into, abort=None: (False, os.path.join(into, "a.mkv"), "550")
        kind, detail = s.tick()
        self.assertIn("download failed", detail)
        self.assertEqual(s._dl_fails, {self.OLD: 1})
        self.assertTrue([e for e in self.events if e[0] == "rename_refresh_failed"])

    def test_a_parked_film_gets_its_turn_back_when_its_file_is_followed(self):
        s = self._sup()
        s._parked[self.OLD] = "download failed 3 times: not found on the NAS"
        s._parked["/Media/b.mkv"] = "download failed 3 times: other"
        s._dl_fails[self.OLD] = 2
        self.assertEqual(s.unpark([self.OLD, "/Media/never-parked.mkv"]), [self.OLD])
        self.assertEqual(list(s.parked()), ["/Media/b.mkv"])
        self.assertEqual(s._dl_fails, {})
        told = [d for k, d in self.events if k == "download_unparked"]
        self.assertEqual([d["path"] for d in told], [self.OLD])


class UploadFailedTests(Pass2Tests):
    """Found 2026-12-28: one upload that failed (a NAS that restarts takes longer than the twelve
    tries a transfer has) failed the FILM, and the bytes it had sent were deleted, so Start again
    sent 40 GB from the first one. A download that fails has always been tried again."""

    PATH = "/Media/Movies/a.mkv"
    FINAL = "/Elsewhere/a {edition-Filtered PG}.mkv"

    def _sending(self, tries=3, answers=None, **kw):
        import settings
        import stages
        settings.set_settings({"download_attempts": tries}, settings.path_for(self.tmp))
        self._ready_map()
        self._queue((self.PATH, "f1", "PG"))
        self.stages = stages.path_for(self.tmp)
        answers = list(answers or [])

        def render(local, sm, remote_dir, abort=None):
            self.renders.append(local)
            stages.begin(self.stages, self.FINAL, "f1")
            if answers and answers.pop(0) == "sent":
                stages.end(self.stages, self.FINAL)
                return "/out/a {edition-Filtered PG}.mkv", {"ok": True}
            return None, {"error": "upload failed: timed out", "upload_failed": True,
                          "output": "/out/a {edition-Filtered PG}.mkv"}
        return self._sup(render=render, **kw)

    def _tick(self, s):
        """One tick, and the stages it took off the NAS."""
        import transfer
        from unittest import mock
        with mock.patch.object(transfer, "discard_stage", return_value=(True, "gone")) as gone:
            got = s.tick()
        return got, [c.args[0] for c in gone.call_args_list]

    def test_it_is_tried_again_and_carries_on_from_what_was_sent(self):
        import stages
        s = self._sending(answers=["failed", "sent"])
        (kind, detail), dropped = self._tick(s)
        self.assertIsNone(kind, "nothing more this tick: the loop takes its pause")
        self.assertIn("upload failed", detail)
        self.assertEqual(dropped, [])
        self.assertEqual(stages.load(self.stages), {self.FINAL: "f1"})
        self.assertEqual(s.load_maps()["f1"]["state"], "ready_for_pass_2")
        self.assertIn("attempt 1 of 3", s.pipeline_for(self.PATH)["waiting"]["reason"])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))
        self.assertEqual(self._tick(s)[0][0], "pass2")
        self.assertEqual(s.load_maps()["f1"]["state"], "done")

    def test_after_its_tries_the_film_is_set_aside_not_failed(self):
        s = self._sending(tries=2)
        self._tick(s)
        self._tick(s)
        self.assertIn("upload failed 2 times", s.parked()[self.PATH])
        self.assertEqual(s.load_maps()["f1"]["state"], "ready_for_pass_2")
        self.assertEqual(s.tick(), (None, "idle"))

    def test_a_good_upload_forgets_the_bad_ones_before_it(self):
        s = self._sending(tries=2, answers=["failed", "sent"])
        self._tick(s)
        self._tick(s)
        self.assertEqual(s._ul_fails, {})

    def test_a_film_removed_mid_upload_leaves_nothing_on_the_nas(self):
        """Wherever it was being sent: the folder in Settings is not the film's own."""
        import stages
        s = self._sending()
        render = s._render

        def removed(*a, **kw):
            got = render(*a, **kw)
            self._queue()
            return got
        s._render = removed
        _got, dropped = self._tick(s)
        self.assertEqual(dropped, [self.FINAL])
        self.assertEqual(stages.load(self.stages), {})

    def test_a_film_removed_after_its_upload_was_stopped_leaves_nothing_either(self):
        import transfer
        from unittest import mock
        s = self._sending()
        self._tick(s)
        with mock.patch.object(transfer, "discard_stage", return_value=(True, "gone")) as gone:
            s.clear_stages()
            self.assertEqual(gone.call_count, 0, "still queued")
            self._queue()
            s.clear_stages()
        self.assertEqual([c.args[0] for c in gone.call_args_list], [self.FINAL])

    BIG = ("segments/seg0000.hevc", "segments/manifest.json", "masked.hevc", "masked.hevc.made.json",
           "a {edition-Filtered PG}.mkv", "a {edition-Filtered PG}.mkv.verified.json", "audio.eac3",
           "fill/taken.f32", "fill/kept/one.npz")
    SMALL = ("keyframes.json", "rpu.bin", "captions/spec.json", "describe/describe.json")

    def _pieces(self, *films):
        """What a render has made of each film by the time it is stopped; the pieces' folder."""
        root = os.path.join(self.tmp, "scratch", "pass2")
        for fp in films:
            for name in self.BIG + self.SMALL:
                path = os.path.join(root, fp, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write("x" * 10)
        return root

    def _left(self, root, fp):
        top = os.path.join(root, fp)
        return sorted(os.path.relpath(os.path.join(d, n), top) for d, _s, names in os.walk(top) for n in names)

    def test_a_film_that_left_the_queue_leaves_no_render_on_the_disk(self):
        """Removed in the middle of its render: up to three times the film, which nothing would ever
        have taken away. The small files a second render starts from stay, as they always do."""
        root = self._pieces("f1", "gone")
        self._map("f1", "ready_for_pass_2")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.clear_stages()
        self.assertEqual(self._left(root, "gone"), sorted(self.SMALL))
        self.assertEqual(self._left(root, "f1"), sorted(self.BIG + self.SMALL))
        self.assertEqual([d["freed_bytes"] for k, d in self.events if k == "cleanup"], [90])

    def test_a_film_with_a_map_keeps_its_render(self):
        root = self._pieces("mapped")
        self._map("mapped", "failed")
        self._queue()
        self._sup().clear_stages()
        self.assertEqual(self._left(root, "mapped"), sorted(self.BIG + self.SMALL))

    def test_no_render_goes_while_a_map_cannot_be_read(self):
        root = self._pieces("mapped")
        self._map("mapped", "failed")
        with open(os.path.join(self.tmp, "maps", "mapped.json"), "w") as f:
            f.write("{")
        self._queue()
        self._sup().clear_stages()
        self.assertEqual(self._left(root, "mapped"), sorted(self.BIG + self.SMALL))

    def test_no_render_goes_while_a_queued_film_has_not_been_looked_at(self):
        """It may be the very film: started again, it is known by its name alone until its scan."""
        root = self._pieces("f1")
        self._queue(("/Media/a.mkv", None, "PG"))
        self._sup().clear_stages()
        self.assertEqual(self._left(root, "f1"), sorted(self.BIG + self.SMALL))

    def test_a_queue_that_cannot_be_read_condemns_nothing(self):
        import transfer
        root = self._pieces("gone")
        from unittest import mock
        s = self._sending()
        self._tick(s)
        with open(worklist.list_path(self.tmp), "w") as f:
            f.write("{")
        with mock.patch.object(transfer, "discard_stage", return_value=(True, "gone")) as gone:
            s.clear_stages()
        self.assertEqual(gone.call_count, 0)
        self.assertEqual(self._left(root, "gone"), sorted(self.BIG + self.SMALL))


class ReconcileTests(Harness):
    def test_a_film_left_running_is_requeued(self):
        """`*_running` means the process that was working on it is gone. Respecting that state would
        idle forever; ignoring it would start a second render beside the first."""
        self._map("f1", "pass1_running")
        self._map("f2", "pass2_running")
        s = self._sup()
        self.assertEqual(sorted(s.reconcile()), ["f1", "f2"])
        maps = s.load_maps()
        self.assertEqual(maps["f1"]["state"], "pass1_queued")
        self.assertEqual(maps["f2"]["state"], "ready_for_pass_2")

    def test_reconcile_says_why_on_the_film(self):
        self._map("f1", "pass1_running")
        s = self._sup()
        s.reconcile()
        self.assertIn("the runner that held it is gone",
                      s.load_maps()["f1"]["state_detail"])

    def test_states_that_are_not_running_are_untouched(self):
        for state in ("unscanned", "awaiting_review", "ready_for_pass_2", "done", "failed"):
            self._map("s_" + state, state)
        s = self._sup()
        self.assertEqual(s.reconcile(), [])

    def test_a_requeued_film_is_then_picked_up(self):
        self._map("f1", "pass1_running")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        self.assertEqual(s.tick(), (None, "idle"), "running must not be work")
        s.reconcile()
        self.assertEqual(s.tick()[0], "pass1")


class CrashTests(Harness):
    def test_an_exception_in_a_stage_marks_the_film_failed_rather_than_killing_the_thread(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))

        def boom(local, tier, abort=None):
            raise RuntimeError("videotoolbox surface exhausted")
        s = self._sup(scan=boom)
        kind, detail = s.tick()
        self.assertEqual(kind, "pass1")
        self.assertIn("videotoolbox", detail)
        self.assertEqual(s.load_maps()["f1"]["state"], "failed")
        self.assertTrue(any(k == "error" for k, _d in self.events))

    def test_the_traceback_is_kept_but_bounded(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(scan=lambda l, t, abort=None: (_ for _ in ()).throw(ValueError("x")))
        s.tick()
        err = [d for k, d in self.events if k == "error"][0]
        self.assertIn("ValueError", err["error"])
        self.assertLessEqual(len(err["traceback"]), 2000)


class LeaseWhileWaitingTests(Harness):
    """User-dictated 2026-12-27: Visionary steps aside only while Expurgate needs the machine.
    Live-caught the same hour: a film waiting at the download for a Plex stream to end held
    Visionary paused for as long as the stream ran."""

    def _sup(self):
        self.calls = []
        return runners.Supervisor(
            state_dir=self.tmp, scratch=os.path.join(self.tmp, "scratch"), download=None,
            scan=None, render=None, now=lambda: "t", sleep=lambda s: None,
            take_lease=lambda why: (self.calls.append("take") or (True, "held")),
            release_lease=lambda why: (self.calls.append("release") or (True, "released")),
            lease_renew_seconds=0)

    def test_the_lease_goes_back_while_the_pass_only_waits_and_returns_when_it_moves(self):
        s = self._sup()
        stop = s._lease("Pass 1 on a.mkv")
        self.assertEqual(self.calls, ["take"])
        s._pipe_changed({"waiting": {"reason": "someone is streaming from Plex", "since": 1}})
        self.assertEqual(self.calls, ["take", "release"])
        s._pipe_changed({"waiting": {"reason": "someone is streaming from Plex", "since": 1}})
        self.assertEqual(self.calls, ["take", "release"], "still waiting: asked once, not every poll")
        s._pipe_changed({"waiting": None})
        self.assertEqual(self.calls, ["take", "release", "take"])
        stop()
        s._end_lease("Pass 1 finished")
        self.assertEqual(self.calls[-1], "release")

    def test_a_wait_with_no_pass_holding_the_lease_touches_nothing(self):
        s = self._sup()
        s._pipe_changed({"waiting": {"reason": "x", "since": 1}})
        s._pipe_changed({"waiting": None})
        self.assertEqual(self.calls, [])

    def test_a_new_pass_starts_working_not_waiting(self):
        s = self._sup()
        s._lease("Pass 1 on a.mkv")
        s._pipe_changed({"waiting": {"reason": "x", "since": 1}})
        s._end_lease("Pass 1 finished")
        del self.calls[:]
        s._lease("Pass 2 on a.mkv")
        s._pipe_changed({"waiting": None})
        self.assertEqual(self.calls, ["take"], "no stale 'waiting' carried into the next pass")


class LeaseTests(Harness):
    def test_a_missing_visionary_is_not_an_error(self):
        """Discretion must not refuse to work because its sibling is absent. A missing lease is a
        scheduling inefficiency, not a failure."""
        self.assertEqual(runners._noop_lease("why")[0], True)
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        # THE REAL DEFAULT LEASE PATH, with Visionary made absent rather than assumed absent: this
        # test used to POST to the live Visionary on :8765 whenever it was running, and now also
        # reads the Settings file — both kept off the live machine here (review 2026-10-06).
        import settings
        import visionary
        live_before = _stat(os.path.expanduser("~/.expurgate/settings.json"))
        real = (settings.STATE_DIR, visionary._post, visionary.running)
        settings.STATE_DIR = self.tmp
        visionary.running = lambda *a, **k: True     # it answers the identity check, then refuses
        posts = []
        visionary._post = lambda path, body, base=None: (posts.append(path) or
                                                          (False, "URLError: connection refused"))
        try:
            s = runners.Supervisor(state_dir=self.tmp, scratch=os.path.join(self.tmp, "scratch"),
                                   download=None,
                                   scan=lambda l, t, abort=None: (self._map("newfp", "awaiting_review"), {}),
                                   render=None, now=lambda: "t", sleep=lambda s: None)
            self.assertEqual(s.tick()[0], "pass1")
        finally:
            settings.STATE_DIR, visionary._post, visionary.running = real
        self.assertEqual(posts, ["/api/yield", "/api/yield"], "take and release were both attempted")
        self.assertEqual(live_before, _stat(os.path.expanduser("~/.expurgate/settings.json")),
                         "the test must not write the live settings file (the app may have)")


class WiringTests(Harness):
    """The app used to build its one Supervisor with no work functions at all."""

    def _downloaded(self, looked, waited=True):
        """The real download step, the film itself already here: what it answers, and what was asked."""
        from unittest import mock
        import streamgate
        import transfer
        here = os.path.join(self.tmp, "in", "a.mkv")
        with mock.patch.object(transfer, "download", return_value=(True, here, "downloaded")), \
                mock.patch.object(transfer, "fetch_sidecars", return_value=looked) as look, \
                mock.patch.object(streamgate, "last", return_value={"busy": True}), \
                mock.patch.object(streamgate, "throttle_enabled", return_value=True), \
                mock.patch.object(streamgate, "wait_for_no_stream", side_effect=[True, waited]) as gate:
            dl = runners.default_work_functions(state_dir=self.tmp, scratch=self.tmp)[0]
            return dl("/Media/a.mkv", os.path.join(self.tmp, "in"), abort="stop"), look, gate

    def test_subtitle_files_nobody_could_look_for_are_a_failed_try(self):
        """It went on without them, and a film's subtitles are read once (bug read 2026-12-29)."""
        (ok, _local, why), look, _gate = self._downloaded((None, "timed out"))
        self.assertFalse(ok)
        self.assertIn("the subtitle files beside it could not be looked for: timed out", why)
        self.assertEqual((look.call_args[1]["abort"], look.call_args[1]["on_wait"]),
                         ("stop", progress.waiting))
        (ok, _local, why), _look, _gate = self._downloaded(([], "0 sidecar subtitle file(s)"))
        self.assertTrue(ok, why)

    def test_a_scan_folder_of_another_file_with_this_name_is_emptied(self):
        """A folder is found by the file's name alone: "S01E01.mkv" of the next show, or the same film in
        another copy, was read with the first one's subtitle files, and could be given its pictures
        (bug read 2026-12-29)."""
        import probe
        import resume
        here, folder = os.path.join(self.tmp, "in", "a.mkv"), runners.film_dir(self.tmp, "/x/a.mkv")
        os.makedirs(os.path.dirname(here))
        with open(here, "wb") as f:
            f.write(b"film")
        for ident, looks in (("another file", 1), (probe.fingerprint(here), 0)):
            os.makedirs(os.path.join(folder, "subs", "sidecar"), exist_ok=True)
            for name in ("subtitles.json", "proxy.mp4", "subs/sidecar/a.en.srt"):
                open(os.path.join(folder, name), "w").close()
            resume.done(folder, ident, "extract", {})
            (ok, _local, _why), look, _gate = self._downloaded(([], "none"))
            self.assertTrue(ok)
            self.assertEqual(look.call_count, looks)
            self.assertEqual(os.path.exists(os.path.join(folder, "proxy.mp4")), not looks)
            self.assertEqual(os.path.exists(os.path.join(folder, "subs", "sidecar", "a.en.srt")), not looks)

    def test_a_stream_is_waited_out_before_the_look(self):
        """Known to be on, it was the reason never to look."""
        (ok, _local, _why), look, gate = self._downloaded(([], "none"))
        self.assertTrue(ok)
        self.assertEqual((look.call_count, gate.call_count), (1, 2))
        (ok, _local, why), look, _gate = self._downloaded(([], "none"), waited=False)
        self.assertEqual((ok, why, look.call_count), (False, cancel.REASON, 0))

    def test_the_default_work_functions_are_callable(self):
        dl, scan, render_fn, up = runners.default_work_functions(state_dir=self.tmp)
        for name, f in (("download", dl), ("scan", scan), ("render", render_fn)):
            self.assertTrue(callable(f), name)
        self.assertIsNone(up, "there is no pass1 upload path and pretending otherwise would hide it")

    def test_a_supervisor_wired_the_way_the_app_wires_it_is_ready(self):
        dl, scan, render_fn, up = runners.default_work_functions(state_dir=self.tmp)
        s = runners.Supervisor(state_dir=self.tmp, download=dl, scan=scan, render=render_fn,
                               upload=up, take_lease=runners._noop_lease,
                               release_lease=runners._noop_lease)
        self.assertEqual(s.ready(), (True, "ready"))

    def test_an_unwired_supervisor_says_so_once_instead_of_failing_every_film(self):
        s = runners.Supervisor(state_dir=self.tmp, take_lease=runners._noop_lease,
                               release_lease=runners._noop_lease)
        ok, why = s.ready()
        self.assertFalse(ok)
        self.assertIn("nothing was wired to the engine", why)
        self.assertFalse(s.start(), "it must refuse to start rather than fail films in turn")
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        kind, detail = s.tick()
        self.assertIsNone(kind)
        self.assertIn("no scan", detail)

    def test_an_edition_goes_beside_the_original_unless_a_folder_is_set(self):
        """The "deliver_to" setting (2026-12-27): empty sends the edition to the film's own
        library folder; a folder sends it there instead, so a run can be proven end to end
        without writing into a Plex library."""
        import pass2
        import settings as settings_mod
        sent = []
        real = pass2.run
        try:
            pass2.run = lambda mpath, source, upload_to=None, abort=None, **k: (sent.append(upload_to), {})[1]
            _dl, _scan, render_fn, _u = runners.default_work_functions(state_dir=self.tmp)
            sm = {"fingerprint": "f1"}
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
            settings_mod.set_settings({"deliver_to": "/MediaVolume3/expurgate-out"},
                                      settings_mod.path_for(self.tmp))
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
        finally:
            pass2.run = real
        self.assertEqual(sent, ["/Media/Movies/A (2001)", "/MediaVolume3/expurgate-out"])

    def test_a_render_is_told_whether_ai_summaries_are_switched_on(self):
        """The "ai_summaries" setting (user-dictated 2026-12-27: "make the ai summaries optional
        behind a swatch in settings"): read as each render starts, so a flip applies to the
        next film without a relaunch."""
        import pass2
        import settings as settings_mod
        seen = []
        real = pass2.run
        try:
            pass2.run = lambda mpath, source, upload_to=None, abort=None, **k: (
                seen.append(k.get("summaries")), {})[1]
            _dl, _scan, render_fn, _u = runners.default_work_functions(state_dir=self.tmp)
            sm = {"fingerprint": "f1"}
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
            settings_mod.set_settings({"ai_summaries": False}, settings_mod.path_for(self.tmp))
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
            settings_mod.set_settings({"ai_summaries": True}, settings_mod.path_for(self.tmp))
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
        finally:
            pass2.run = real
        self.assertEqual(seen, [True, False, True])

    def test_a_render_is_told_whether_muted_words_are_to_be_filled(self):
        """The "sound_fill" setting, read as each render starts like the summaries' switch."""
        import pass2
        import settings as settings_mod
        seen = []
        real = pass2.run
        try:
            pass2.run = lambda mpath, source, upload_to=None, abort=None, **k: (
                seen.append((k.get("sound_fill"), k.get("summaries"))), {})[1]
            _dl, _scan, render_fn, _u = runners.default_work_functions(state_dir=self.tmp)
            sm = {"fingerprint": "f1"}
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
            settings_mod.set_settings({"sound_fill": False}, settings_mod.path_for(self.tmp))
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
            settings_mod.set_settings({"sound_fill": True}, settings_mod.path_for(self.tmp))
            render_fn("/local/a.mkv", sm, "/Media/Movies/A (2001)")
        finally:
            pass2.run = real
        self.assertEqual(seen, [(True, True), (False, True), (True, True)])

    def test_the_fills_working_files_leave_with_the_edition(self):
        """The film's own sound in its muted words is kept for the mute gate and nothing
        else (soundfill's `taken`): it goes when the edition's upload is verified."""
        out = "/scratch/pass2/x/A (2001) {edition-Filtered PG}.mkv"
        left = runners.render_leftovers(out, {"stages": {"upload": {"remote": "/Media/A.mkv"}}})
        for name in ("taken.f32", "fills.f32", "fill.json"):
            self.assertIn("/scratch/pass2/x/fill/" + name, left)
        self.assertEqual(left[:3], [out, out + ".verified.json", "/scratch/pass2/x/audio.eac3"])
        self.assertEqual(runners.render_leftovers(out, {"stages": {}}), [])

    def test_a_forgotten_step_record_is_gone_from_memory_and_disk(self):
        s = runners.Supervisor(state_dir=self.tmp, take_lease=runners._noop_lease,
                               release_lease=runners._noop_lease)
        s._pipe("/Media/a.mkv")
        s._pipe("/Media/b.mkv")
        s._save_pipes()
        self.assertTrue(s.forget_pipeline("/Media/a.mkv"))
        self.assertIsNone(s.pipeline_for("/Media/a.mkv"))
        with open(os.path.join(self.tmp, "pipelines.json")) as f:
            self.assertEqual(sorted(json.load(f)), ["/Media/b.mkv"])
        self.assertFalse(s.forget_pipeline("/Media/a.mkv"), "nothing left to forget")

    def test_each_film_scans_into_its_own_directory(self):
        """Review asset names are per-moment, so a shared scratch made film 2 overwrite film 1."""
        seen = []
        import pass1
        real = pass1.run
        try:
            pass1.run = lambda source, out_dir=None, tier="PG", **k: (seen.append(out_dir), (None, {"error": "x"}))[1]
            _dl, scan, _r, _u = runners.default_work_functions(state_dir=self.tmp,
                                                              scratch=os.path.join(self.tmp, "s"))
            scan("/Media/Movies/Alpha (2001).mkv", "PG")
            scan("/Media/Movies/Beta (2002).mkv", "PG")
        finally:
            pass1.run = real
        self.assertEqual(len(set(seen)), 2, seen)
        self.assertIn("Alpha (2001)", seen[0])


class StateAdvanceTests(Pass2Tests):
    """Extends Pass2Tests for its _ready_map/_sup fixtures."""

    def test_a_finished_render_lands_on_done(self):
        """It used to stay in ready_for_pass_2, so the supervisor re-rendered the same film forever
        and no other queued film's Pass 2 ever ran."""
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        s = self._sup()
        kind, detail = s.tick()
        self.assertEqual(kind, "pass2")
        self.assertEqual(s.load_maps()["f1"]["state"], "done")
        # And the next tick finds nothing, rather than the same film again.
        self.assertIsNone(s.tick()[0])

    def test_a_card_the_render_added_to_the_map_outlives_it(self):
        """The last listen puts a word it still heard into the film's map (listened.py), and the
        runner wrote the copy it had read before the render over it: a new render of the same map
        said the word again."""
        for out in ("/Media/Movies/out.mkv", None):
            self._ready_map()
            self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
            s = self._sup()

            def adds(source, sm, remote_dir, abort=None):
                path = segmap.map_path(self.maps_dir, "f1")
                now, _why = segmap.load(path)
                now["moments"].append(dict(now["moments"][0], id="m1", decision="mute", category="language"))
                segmap.save(now, path)
                return out, {} if out else {"error": "a gate refused it"}
            s._render = adds
            s.tick()
            sm = s.load_maps()["f1"]
            self.assertEqual((sm["state"], [m["id"] for m in sm["moments"]]),
                             ("done" if out else "failed", ["m0", "m1"]))

    def test_pass2_running_is_persisted_so_a_killed_render_can_be_reconciled(self):
        """Nothing wrote it, which made reconcile() unreachable: the states it resets could not
        exist on disk."""
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        seen = {}
        s = self._sup()

        def peek(source, sm, remote_dir, abort=None):
            seen["state"] = s.load_maps()["f1"]["state"]
            return "/Media/Movies/out.mkv", {}

        s._render = peek
        s.tick()
        self.assertEqual(seen.get("state"), "pass2_running")

    def test_a_failed_render_is_recorded_not_retried_forever(self):
        self._ready_map()
        self._queue(("/Media/Movies/a.mkv", "f1", "PG"))
        s = self._sup()
        s._render = lambda source, sm, remote, abort=None: (None,
                                                           {"error": "refused: frame mismatch"})
        kind, _detail = s.tick()
        self.assertEqual(kind, "pass2")
        sm = s.load_maps()["f1"]
        self.assertEqual(sm["state"], "failed")
        self.assertIn("frame mismatch", sm.get("state_detail") or "")
        self.assertIsNone(s.tick()[0], "a failed film must not be picked again")

    def test_a_scan_failure_before_a_fingerprint_stops_being_re_picked(self):
        """With no map there is no state to set, so the failure lives on the work-list item.

        Without it the film reads `unscanned`, which is in PASS1_READY, and it was re-downloaded and
        re-scanned on every tick while the rest of the queue never got a turn."""
        self._queue(("/Media/a.mkv", None, "PG"))
        s = self._sup()
        s._scan = lambda local, tier, abort=None: (None, {"error": "unusable frame rate"})
        kind, _detail = s.tick()
        self.assertEqual(kind, "pass1")
        wl = s.load_list()
        self.assertIn("unusable frame rate", wl["items"][0].get("failed") or "")
        self.assertEqual(worklist.state_of(wl["items"][0], s.load_maps()), "failed")
        self.assertIsNone(s.tick()[0], "it must not be scanned again")

    def test_an_unusable_map_blocks_its_film_instead_of_rescanning_over_the_review(self):
        """load_maps used to drop it silently; a film with no map reads `unscanned`, so Pass 1 would
        rebuild it over the review the unusable map was holding."""
        import json as _json
        p = os.path.join(self.maps_dir, "bad.json")
        os.makedirs(self.maps_dir, exist_ok=True)
        with open(p, "w") as f:
            _json.dump({"schema": 999, "fingerprint": "f1", "state": "awaiting_review"}, f)
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        _usable, bad = s.load_maps_report()
        self.assertIn("f1", bad)
        kind, detail = s.tick()
        self.assertIsNone(kind)
        self.assertIn("unusable", detail)
        self.assertEqual(self.downloads, [], "it must not re-download to re-scan")


class ThreadTests(Harness):
    def test_start_is_idempotent_and_stop_joins(self):
        self._map("f1", "awaiting_review")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(auto_stop=False)        # idle on purpose: the test is about a LIVE worker
        self.assertTrue(s.start())
        self.assertFalse(s.start(), "a second start must not spawn a second worker")
        self.assertTrue(s.running())
        self.assertTrue(s.stop(timeout=5))
        self.assertFalse(s.running())

    def test_starting_reconciles_before_taking_work(self):
        self._map("f1", "pass1_running")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()
        s.start()
        s.stop(timeout=5)
        self.assertTrue(any(k == "reconciled" for k, _d in self.events))


class DeactivateStopsTheWorkTests(Harness):
    """User-dictated 2026-10-07: "the deactivate should ACTUALLY deactivate the pipeline", and
    "it should continue where it left off when re-activated"."""

    def test_deactivate_cancels_the_pass_in_flight_and_keeps_the_source(self):
        import cancel
        import threading
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s, seen = None, {}

        def scan(local, tier, abort=None):
            t = threading.Thread(target=s.disarm)
            t.start()
            t.join(5)
            seen["stopped"] = cancel.stopped(abort)
            return None, {"cancelled": True, "error": cancel.REASON}
        s = self._sup(scan=scan)
        s.tick()
        self.assertTrue(seen["stopped"], "the pass's token was set at once")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")),
                        "a paused film keeps its 47 GB source")
        self.assertTrue(any(k == "paused" for k, _d in self.events))

    def test_a_paused_film_is_back_in_line_at_once(self):
        """Found 2026-12-28: its map went on saying "rendering" until the next Activate, so the
        page offered Continue, which was refused ("this film is already pass2 running"), and
        the film could not be removed."""
        from unittest import mock
        m = {"id": "m0", "category": "nudity", "label": "X", "start_frame": 10, "end_frame": 20,
             "shot_id": 0, "severity": 4, "bucket": "review", "decision": "blackout"}
        self._map("f1", "ready_for_pass_2", [m])
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = None

        def render(local, sm, remote_dir, abort=None):
            self.assertEqual(s.load_maps()["f1"]["state"], "pass2_running")
            s.disarm()
            return None, {"cancelled": True, "error": "cancelled"}
        s = self._sup(render=render)
        with mock.patch.object(runners.progress, "deactivate"):
            s.tick()
        self.assertEqual(s.load_maps()["f1"]["state"], "ready_for_pass_2")

    def test_a_failed_download_keeps_its_bytes_for_the_retry(self):
        """Review 2026-10-07: a whole file whose read-back verify hit a NAS blip was deleted by the
        supervisor and fetched again from byte 0 — transfer.download deletes a bad copy itself."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup()

        def download(p, into, abort=None):
            local = os.path.join(into, "a.mkv")
            os.makedirs(into, exist_ok=True)
            with open(local, "wb") as f:
                f.write(b"x" * 100)
            return False, local, "download verify failed: timed out"
        s._download = download
        s.tick()
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))

    def test_a_removed_film_still_loses_its_source(self):
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = None

        def scan(local, tier, abort=None):
            wl = s.load_list()
            wl["items"] = []
            s.save_list(wl)
            return None, {"error": "x"}
        s = self._sup(scan=scan)
        s.tick()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "scratch", "in", "a.mkv")))

if __name__ == "__main__":
    unittest.main()


class ActivatedAgainTests(Harness):
    """Deactivate, then Activate: what the second press finds (2026-12-28). Every test before this
    either ticked by hand or started a supervisor once, and an app is switched on and off all day."""

    def _until(self, what, seconds=5.0):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if what():
                return True
            time.sleep(0.01)
        return False

    def test_a_session_pauses_the_second_run_too(self):
        """The watcher was started while the stop flag of the run before was still up, saw it
        and ended: from the second Activate on, nothing paused for an AI session."""
        talking = []
        # No film: the run stays on (auto_stop off) with nothing to do.
        s = self._sup(auto_stop=False, ai_probe=lambda: bool(talking), ai_enabled=lambda: True,
                      ai_sleep=lambda _s: time.sleep(0.01))
        s._sleep = lambda _s: time.sleep(0.01)
        self.addCleanup(runners.procs.unfreeze)
        for _again in range(2):
            self.assertTrue(s.start())
            self.addCleanup(s.disarm)
            watcher = s._ai_thread
            talking.append(1)
            self.assertTrue(self._until(lambda: s.ai_paused), "run %d: not paused" % (_again + 1))
            del talking[:]
            self.assertTrue(self._until(lambda: not s.ai_paused))
            s.disarm()
            self.assertTrue(self._until(lambda: not s.running()))
            # The watcher of a run ends with it, as it does while the app is left off for a while.
            self.assertTrue(self._until(lambda: not watcher.is_alive()))

    def test_a_render_stopped_and_started_again_at_once_goes_on(self):
        """Activate pressed before the stopped render had let go: the same thread carried on, the
        film's map still said "rendering", and nothing takes a film that says that. The pipeline
        found nothing to do and switched itself off with the film in the middle of its render."""
        self._map("f1", "ready_for_pass_2")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        started, go = threading.Event(), threading.Event()
        calls = []

        def render(local, sm, remote_dir, abort=None):
            calls.append(local)
            if len(calls) == 1:
                started.set()
                abort.wait(5)
                go.wait(5)                          # still on its way out when Activate comes
                return None, {"error": "cancelled", "cancelled": True}
            return "/out/a.mkv", {"ok": True}
        s = self._sup(render=render)
        s._sleep = lambda _s: time.sleep(0.01)
        s.start()
        self.assertTrue(started.wait(5))
        s.disarm()
        self.assertTrue(s.start())
        go.set()
        self.assertTrue(self._until(lambda: not s.running()))
        self.assertEqual(len(calls), 2, "the film was left in the middle of its render")
        self.assertEqual(s.load_maps()["f1"]["state"], "done")

    def test_a_stop_that_lands_as_a_pass_begins_is_not_lost(self):
        """Deactivate cancels the pass through its token. Pressed in the moment before the pass
        had one, there was nothing to cancel and the film ran on for hours, switched off."""
        self._map("f1", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        for kind, state in (("pass1", "unscanned"), ("pass2", "ready_for_pass_2")):
            self._map("f1", state)
            s = self._sup()
            real = s.ready

            def pressed(k=None, real=real, s=s):
                s.disarm()                          # after the loop looked, before the token
                return real(k)
            s.ready = pressed
            got, why = s.tick()
            self.assertEqual((got, self.downloads, self.scans, self.renders), (kind, [], [], []), why)

    def test_a_stage_killed_by_deactivate_is_a_pause_whatever_it_calls_it(self):
        """Deactivate kills the child a stage is waiting on, and not every stage says "cancelled"
        of that: "x265 exited -9" marked the film failed, for a person to find and retry, when all
        anybody had done was switch the pipeline off."""
        def died(abort):
            return None, {"error": "x265 exited -9"}

        def raised(abort):
            raise RuntimeError("the worker went away")
        for how in (died, raised):
            for state in ("unscanned", "ready_for_pass_2"):
                with self.subTest(how=how.__name__, state=state):
                    self._map("f1", state)
                    self._queue(("/Media/a.mkv", "f1", "PG"))
                    s = None

                    def work(*_a, **kw):
                        s.disarm()
                        return how(kw["abort"])
                    s = self._sup(scan=work, render=work)
                    s.tick()
                    s.reconcile()
                    self.assertEqual(s.load_maps()["f1"]["state"], state)
                    item = s.load_list()["items"][0]
                    self.assertIsNone(item.get("failed"))
                    self.assertTrue(os.path.exists(os.path.join(self.tmp, "scratch", "in",
                                                                "a.mkv")), "the source is kept")

    def test_a_stage_that_fails_by_itself_is_still_a_failure(self):
        self._map("f1", "ready_for_pass_2")
        self._queue(("/Media/a.mkv", "f1", "PG"))
        s = self._sup(render=lambda *_a, **_k: (None, {"error": "x265 exited -9"}))
        s.tick()
        self.assertEqual(s.load_maps()["f1"]["state"], "failed")


class MeasurementTests(Harness):
    """Phase 7's numbers have to come from the runs that HAPPENED, not from a run staged to be
    measured — a harness that fires only when somebody switches it on measures the careful runs and
    misses every ordinary one, and the ordinary ones are the schedule."""

    import batch as _batch

    def _record(self, sup):
        run, why = self._batch.load(self._batch.batch_path(self.tmp, sup._batch_id))
        self.assertIsNotNone(run, why)
        return run

    def test_a_pass1_scan_writes_its_timings_without_being_asked(self):
        def _scan(local, tier, abort=None):
            sm = self._map("newfp", "awaiting_review")
            return sm, {"stages": {"extract": {"seconds": 610.0, "load_start": 2.0,
                                               "load_end": 3.0}}}
        self._map("f2", "unscanned")
        self._queue(("/Media/b.mkv", "f2", "PG"))
        sup = self._sup(scan=_scan)
        sup.tick()
        rows = self._batch.rows_for(self._record(sup), stage="extract")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["seconds"], 610.0)
        self.assertEqual(rows[0]["film"], "b.mkv")

    def test_the_source_runtime_comes_from_the_map_so_the_rate_is_comparable(self):
        """Wall clock does not transfer between films of different length; seconds per source
        minute is the only figure that does."""
        def _scan(local, tier, abort=None):
            sm = self._map("newfp", "awaiting_review")      # duration_s is 100.0 -> 1.667 min
            return sm, {"stages": {"extract": {"seconds": 100.0, "load_start": 1.0,
                                               "load_end": 1.0}}}
        self._map("f2", "unscanned")
        self._queue(("/Media/b.mkv", "f2", "PG"))
        sup = self._sup(scan=_scan)
        sup.tick()
        row = self._batch.rows_for(self._record(sup), stage="extract")[0]
        self.assertEqual(row["runtime_minutes"], 1.67)
        self.assertEqual(row["seconds_per_source_minute"], 59.88)

    def test_a_FAILED_scan_is_still_measured(self):
        """A batch that only records successes reports itself as faster than it was."""
        def _scan(local, tier, abort=None):
            return None, {"error": "probe failed",
                          "stages": {"extract": {"seconds": 12.0, "error": "probe failed",
                                                 "load_start": 1.0, "load_end": 1.0}}}
        self._map("f2", "unscanned")
        self._queue(("/Media/b.mkv", "f2", "PG"))
        sup = self._sup(scan=_scan)
        sup.tick()
        rows = self._batch.rows_for(self._record(sup), stage="extract", ok_only=False)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["ok"])

    def test_a_render_is_measured_too_and_kept_apart_from_pass1(self):
        """A human review sits between the passes, so summing them would describe a schedule nobody
        runs."""
        m = segmap.new_moment("m0", "nudity", "X", 0, 10, 0)
        m["decision"] = "black_box"
        self._map("f1", "ready_for_pass_2", [m])
        self._queue(("/Media/a.mkv", "f1", "PG"))

        def _render(local, sm, remote_dir, abort=None):
            return "/out/a.mkv", {"stages": {"render": {"seconds": 2400.0, "load_start": 2.0,
                                                        "load_end": 2.0}}}
        sup = self._sup(render=_render)
        sup.tick()
        f = self._batch.per_film(self._record(sup))["a.mkv"]
        self.assertEqual(f["pass2_seconds"], 2400.0)
        self.assertEqual(f["pass1_seconds"], 0.0)

    def test_several_films_accumulate_into_ONE_batch_record(self):
        """The runner restarts whenever the app does, and a batch that reset on restart would report
        a five-film night as five one-film batches and lose every cross-film median."""
        def _scan_a(local, tier, abort=None):
            sm = self._map("fa", "awaiting_review")
            return sm, {"stages": {"extract": {"seconds": 100.0, "load_start": 1.0, "load_end": 1.0}}}
        self._map("f2", "unscanned")
        self._queue(("/Media/b.mkv", "f2", "PG"))
        sup = self._sup(scan=_scan_a)
        sup.tick()
        # A SECOND supervisor, as after an app restart, with the same batch id.
        self._map("f3", "unscanned")
        self._queue(("/Media/c.mkv", "f3", "PG"))
        sup2 = self._sup(scan=_scan_a)
        sup2.tick()
        run = self._record(sup2)
        self.assertEqual(len({r["film"] for r in run["stages"]}), 2)

    def test_a_broken_measurement_never_fails_the_film(self):
        """The numbers are for a table. Losing the table is not a reason to lose a render that
        already succeeded."""
        def _scan(local, tier, abort=None):
            sm = self._map("newfp", "awaiting_review")
            return sm, {"stages": {"extract": "not a dict at all"}}
        self._map("f2", "unscanned")
        self._queue(("/Media/b.mkv", "f2", "PG"))
        kind, detail = self._sup(scan=_scan).tick()
        self.assertEqual(kind, "pass1")
        self.assertIn("scanned", detail)


class AiPauseTests(Harness):
    """The AI-session auto-pause (2026-12-26, the Ally move). Adam: "an ai session should
    automatically pause any processing in expurgate until the ai session is done". The backend on
    11435 answers only WHILE a session is awake, so: it answers -> freeze; it has stopped
    answering -> carry on.

    REVIEW 2026-12-27: the first version had this exactly backwards — it froze when the backend
    went AWAY and resumed when a chat started, so every scan ran flat out against a live chat and
    then sat frozen for good once the chat ended. These tests pinned that inversion; they now pin
    the rule as dictated. Injected probe, no network, no ~/.expurgate."""

    def _pause(self, probe, **kw):
        self.pause_events = []
        return runners.AiSessionPause(
            probe=probe,
            on_pause=lambda n: self.pause_events.append(("pause", n)),
            on_resume=lambda n: self.pause_events.append(("resume", n)),
            sleep=lambda _s: None, **kw)

    def test_a_machine_with_no_ai_backend_never_pauses(self):
        """The Mac engine has nothing on 11435, ever. "Not answering" is the ordinary state and
        must never freeze a pass."""
        ap = self._pause(lambda: False)
        for _ in range(5):
            self.assertFalse(ap.check())
        self.assertEqual(self.pause_events, [])

    def test_a_session_that_answers_pauses_at_once_and_resumes_when_it_is_gone(self):
        up = [False]
        ap = self._pause(lambda: up[0])
        self.assertFalse(ap.check())
        up[0] = True
        self.assertTrue(ap.check())             # one answer is a session: pause now
        self.assertTrue(ap.paused)
        self.assertEqual([k for k, _n in self.pause_events], ["pause"])
        self.assertTrue(ap.check())             # still awake: still paused, and not re-announced
        self.assertEqual([k for k, _n in self.pause_events], ["pause"])
        up[0] = False
        self.assertTrue(ap.check())             # one refused probe is a hiccup, not the end
        self.assertFalse(ap.check())            # two in a row: the session is over
        self.assertEqual([k for k, _n in self.pause_events], ["pause", "resume"])

    def test_one_refused_probe_inside_a_session_does_not_thaw_anything(self):
        seq = iter([True, False, True, False, True])
        ap = self._pause(lambda: next(seq))
        for _ in range(5):
            self.assertTrue(ap.check())
        self.assertEqual([k for k, _n in self.pause_events], ["pause"])

    def test_a_probe_that_raises_counts_as_down_and_never_kills_the_watcher(self):
        state = {"mode": "up"}

        def _probe():
            if state["mode"] == "up":
                return True
            raise OSError("connection refused")

        ap = self._pause(_probe)
        self.assertTrue(ap.check())
        state["mode"] = "raise"
        ap.check()
        self.assertFalse(ap.check())            # raised probes are failed probes: resumed
        import threading
        stop = threading.Event()
        ap2 = self._pause(_probe)
        ap2._sleep = lambda _s: stop.set()
        ap2.run(stop)

    def test_a_session_still_loading_its_model_pauses_too(self):
        """11435 answers only once the AI's model is on the card, and it cannot get there
        while we hold the card (found 2026-12-28). Its unit has a process seconds earlier."""
        real = (runners.card.session_in_use, runners._http_probe)
        try:
            for coming, answers, want in ((True, False, True), (False, True, True),
                                          (False, False, False)):
                runners.card.session_in_use = lambda: coming
                runners._http_probe = lambda: answers
                self.assertEqual(runners._session_probe(), want)
                self.assertEqual(self._pause(None).check(), want)
                runners.procs.unfreeze()
        finally:
            runners.card.session_in_use, runners._http_probe = real

    def test_switching_the_setting_off_resumes_at_once(self):
        """The toggle's point: hand the machine back NOW, while the chat is still open."""
        state = {"on": True, "up": True}
        ap = self._pause(lambda: state["up"], enabled=lambda: state["on"])
        self.assertTrue(ap.check())
        state["on"] = False
        self.assertFalse(ap.check())
        self.assertEqual([k for k, _n in self.pause_events], ["pause", "resume"])
        self.assertFalse(ap.check())            # and it stays off while the session stays up
        self.assertEqual(len(self.pause_events), 2)

    def test_a_watcher_that_stops_while_paused_thaws_what_it_froze(self):
        """Deactivate ends the watcher. Children left SIGSTOPped would hold their files and the
        GPU with nobody left to wake them, and a SIGTERM cannot land on a stopped process."""
        import threading
        stop = threading.Event()
        ap = self._pause(lambda: True)
        ap._sleep = lambda _s: stop.set()
        ap.run(stop)
        self.assertFalse(ap.paused)
        self.assertEqual([k for k, _n in self.pause_events], ["pause", "resume"])

    def test_a_film_that_stands_still_for_a_session_says_that_it_waits(self):
        """The local AI keeps its model for ten minutes after its last answer, one where somebody is named. Only a
        step that waited for the card said so: an encode stood still nine minutes longer than it had to (2026-12-29)."""
        path, up, busy, t = os.path.join(self.tmp, "ally-bg.wanted"), [True], [True], [100.0]
        ap = self._pause(lambda: up[0], wanted=path, busy=lambda: busy[0], now=lambda: t[0])
        ap.check()
        with open(path) as f:
            self.assertEqual(f.read(), "Expurgate\n")
        os.unlink(path)
        t[0] += 50                              # a mark that is old says nothing: it is said again
        ap.check()
        self.assertTrue(os.path.exists(path))
        up[0] = False
        ap.check()
        ap.check()
        self.assertFalse(ap.paused)
        self.assertFalse(os.path.exists(path), "nobody waits any more")

    def test_an_engine_with_nothing_to_do_does_not_hurry_a_session(self):
        path, up = os.path.join(self.tmp, "ally-bg.wanted"), [True]
        ap = self._pause(lambda: up[0], wanted=path, busy=lambda: False)
        self.assertTrue(ap.check())
        self.assertFalse(os.path.exists(path))

    def test_the_supervisor_is_busy_while_it_has_a_film_in_hand(self):
        s = self._sup(ai_probe=lambda: False)
        self.assertFalse(s._ai._busy())
        s.current = ("pass2", "/Media/a.mkv")
        self.assertTrue(s._ai._busy())

    def test_the_supervisor_stops_starting_work_while_a_session_is_awake(self):
        self._map("f1", "unscanned")
        self._map("f2", "unscanned")
        self._queue(("/Media/a.mkv", "f1", "PG"), ("/Media/b.mkv", "f2", "PG"))
        state = {"up": False}
        s = self._sup(ai_probe=lambda: state["up"], ai_enabled=lambda: True)
        s._ai.check()                           # the watcher thread is not run in tests
        self.assertEqual(s.tick()[0], "pass1")  # no session: work proceeds
        state["up"] = True
        self.assertTrue(s._ai.check())          # a chat started
        kind, why = s.tick()
        self.assertIsNone(kind)
        self.assertEqual(why, runners.AiSessionPause.REASON)
        self.assertEqual(len(self.scans), 1)    # the paused tick started nothing new
        state["up"] = False
        s._ai.check()
        s._ai.check()                           # two refusals: the chat is over
        kind, _why = s.tick()
        self.assertEqual(kind, "pass1")         # resumed: the next film goes

    def test_freeze_and_unfreeze_really_stop_a_child(self):
        """The plumbing under the state machine, on a real process: SIGSTOP parks it, and
        os.waitpid says so; SIGCONT lets it run again."""
        import procs
        import subprocess
        import sys
        import threading
        import time
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        stop = procs.watchdog(p, threading.Event())
        try:
            self.assertGreaterEqual(procs.freeze(), 1)
            stopped = False
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    _pid, st = os.waitpid(p.pid, os.WNOHANG | os.WUNTRACED)
                    stopped = os.WIFSTOPPED(st)
                except OSError:
                    stopped = False
                if stopped:
                    break
                time.sleep(0.05)
            self.assertTrue(stopped, "the child never reported stopped")
            self.assertGreaterEqual(procs.unfreeze(), 1)
            time.sleep(0.2)
            self.assertIsNone(p.poll())         # still alive, running again
        finally:
            p.kill()
            stop()
            p.wait()


class KindOfFileTests(Harness):
    """A film the app cannot make was downloaded whole, 80 GB of it, and refused by the scan (2026-12-30)."""

    PATH = "/Media/Movies/a.avi"

    def _look(self, answer):
        self.looks = []

        def look(nas, folder, abort=None, on_wait=None):
            self.looks.append((nas, folder, on_wait))
            if isinstance(answer, Exception):
                raise answer
            return answer
        self._map("f1", "unscanned", [])
        self._queue((self.PATH, "f1", "PG"))
        return self._sup(remote_look=look)

    def test_it_is_refused_before_its_first_byte_and_set_aside_with_the_reason(self):
        s = self._look("the file is an AVI")
        self.assertEqual(s.tick(), (None, "the file is an AVI"))
        self.assertEqual((self.downloads, self.scans), ([], []))
        self.assertEqual(self.looks, [(self.PATH, os.path.join(self.tmp, "scratch"), progress.waiting)])
        self.assertIn("the file is an AVI", s.parked()[self.PATH])
        self.assertIn("the file is an AVI", s.pipeline_for(self.PATH)["error"]["message"])

    def test_one_that_can_be_made_or_cannot_be_asked_goes_on(self):
        for answer in (None, OSError("away")):
            self.downloads[:] = []
            s = self._look(answer)
            self.assertEqual(s.tick()[0], "pass1")
            self.assertEqual((self.downloads, s.parked()), ([self.PATH], {}))

    def test_the_engine_hands_it_the_nas(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(runners.__file__)), "dashboard", "server.py")) as f:
            self.assertIn("remote_look=transfer.unusable", f.read())


class RoomForTheFilmTests(Harness):
    """A film does not start on a disk that cannot hold its render (diskroom.py, 2026-12-27). The
    need is the film's own (diskroom.need_gb, from its size on the NAS and its picture's), and the disk is the one
    THIS engine works on. It was one fixed number taken from the Mac, read only by Setup."""

    PATH = "/Media/Movies/a.mkv"
    GIB = 2 ** 30

    def _film(self, state="unscanned", moments=()):
        self._map("f1", state, list(moments))
        self._queue((self.PATH, "f1", "PG"))

    def _room(self, free, size_gb=50):
        return self._sup(disk_free=lambda folder: free,
                         remote_size=lambda nas, **_kw: size_gb * self.GIB)

    def test_a_scan_does_not_start_without_room_and_the_film_is_set_aside(self):
        self._film()
        s = self._room(156.0)                   # 50 GB needs 160
        kind, detail = s.tick()
        self.assertIsNone(kind)
        self.assertIn("this film is 50 GB", detail)
        self.assertIn("156 GB free", detail)
        self.assertEqual(self.downloads, [], "not one byte was asked for")
        self.assertIn("more room on the Ally", s.parked()[self.PATH])
        self.assertIn("Activate to try again", s.pipeline_for(self.PATH)["error"]["message"])
        self.assertEqual([d["path"] for k, d in self.events if k == "download_parked"], [self.PATH])

    def test_the_same_disk_takes_a_smaller_film(self):
        self._film()
        s = self._room(156.0, size_gb=48)
        self.assertEqual(s.tick()[0], "pass1")
        self.assertEqual(s.parked(), {})

    def test_a_render_does_not_start_without_room_either(self):
        m = {"id": "m0", "category": "nudity", "label": "X", "start_frame": 10, "end_frame": 20,
             "shot_id": 0, "severity": 4, "bucket": "review", "decision": "black_box"}
        self._film("ready_for_pass_2", [m])
        s = self._room(20.0)
        kind, _detail = s.tick()
        self.assertIsNone(kind)
        self.assertEqual((self.downloads, self.renders), ([], []))
        self.assertIn(self.PATH, s.parked())

    def test_the_disk_asked_is_the_engines_own_and_the_size_is_the_nas_files(self):
        import cancel
        self._film()
        disks, sizes = [], []

        def size(nas, abort=None, on_wait=None):
            sizes.append((nas, abort is cancel.token(self.PATH), on_wait))
            return 50 * self.GIB
        s = self._sup(disk_free=lambda folder: disks.append(folder) or 2000.0, remote_size=size)
        self.assertEqual(s.tick()[0], "pass1")
        self.assertEqual(disks, [os.path.join(self.tmp, "scratch")])
        # A NAS that does not answer is waited for: said on the page, and Deactivate is heard.
        self.assertEqual(sizes, [(self.PATH, True, progress.waiting)])

    def test_what_the_film_already_holds_is_not_held_against_it(self):
        """A restart far into a download, or a render to carry on from: the disk is short
        BECAUSE the film is on it (Drive, 2026-12-27: 44 GB downloaded and 70 GB rendered)."""
        import diskroom
        from unittest import mock
        self._film()
        s = self._room(40.0)                    # needs 160, holds 130: 30 more, and 40 is free
        with mock.patch.object(diskroom, "held_gb", return_value=130.0) as held:
            self.assertEqual(s.tick()[0], "pass1")
        scratch = os.path.join(self.tmp, "scratch")
        self.assertEqual(held.call_args[0][0], [os.path.join(scratch, "in", "a.mkv"),
                                                os.path.join(scratch, "pass2", "f1")])

    def test_a_disk_that_cannot_be_asked_does_not_stop_a_film(self):
        self._film()

        def broken(folder):
            raise OSError("stale handle")
        s = self._sup(disk_free=broken, remote_size=lambda nas, **_kw: 50 * self.GIB)
        self.assertEqual(s.tick()[0], "pass1")

    def test_a_disk_that_gives_no_answer_does_not_stop_a_film(self):
        self._film()
        self.assertEqual(self._room(None).tick()[0], "pass1")

    def test_a_size_that_cannot_be_read_does_not_stop_a_film(self):
        self._film()
        s = self._sup(disk_free=lambda folder: 1.0, remote_size=lambda nas, **_kw: None)
        self.assertEqual(s.tick()[0], "pass1")

    def test_room_the_last_film_has_just_given_up_is_waited_for(self):
        """Live-caught 2026-12-27 on the Ally: Drive was set aside for room ("101 GB free")
        seconds after a 37 GB edition was deleted; the same disk read 136 GB a moment later.
        Its filesystem counts a deleted file until the deletion is written down, up to 30 s,
        and a finished film is deleted the moment before the next one asks."""
        self._film()
        readings, settled = [150.0, 187.0], []
        s = self._sup(disk_free=lambda folder: readings.pop(0),
                      remote_size=lambda nas, **_kw: 50 * self.GIB,
                      disk_settle=lambda: settled.append(1))
        self.assertEqual(s.tick()[0], "pass1")
        self.assertEqual(settled, [1])
        self.assertEqual(s.parked(), {})

    def test_a_disk_with_room_is_not_made_to_settle(self):
        self._film()
        settled = []
        s = self._sup(disk_free=lambda folder: 2000.0, remote_size=lambda nas, **_kw: 50 * self.GIB,
                      disk_settle=lambda: settled.append(1))
        self.assertEqual(s.tick()[0], "pass1")
        self.assertEqual(settled, [])

    def test_a_disk_still_short_once_settled_sets_the_film_aside_with_what_it_has_now(self):
        self._film()
        readings = [110.0, 156.0]
        s = self._sup(disk_free=lambda folder: readings.pop(0),
                      remote_size=lambda nas, **_kw: 50 * self.GIB, disk_settle=lambda: None)
        kind, detail = s.tick()
        self.assertIsNone(kind)
        self.assertIn("156 GB free", detail)
        self.assertEqual(self.downloads, [])

    def test_a_disk_that_cannot_settle_is_judged_on_what_it_said(self):
        self._film()

        def broken():
            raise OSError("no")
        s = self._sup(disk_free=lambda folder: 156.0, remote_size=lambda nas, **_kw: 50 * self.GIB,
                      disk_settle=broken)
        kind, detail = s.tick()
        self.assertIsNone(kind)
        self.assertIn("156 GB free", detail)

    def test_the_picture_is_asked_for_and_counts_for_what_it_is(self):
        """A film with much sound is not refused for a picture it does not have."""
        self._film()
        asked = []

        def picture(nas, size, abort=None, on_wait=None):
            asked.append((nas, size))
            return 30 * self.GIB
        s = self._sup(disk_free=lambda folder: 125.0, remote_size=lambda nas, **_kw: 50 * self.GIB, remote_picture=picture)
        self.assertEqual(s.tick()[0], "pass1")                 # 50 and twice 30 and 10: 120
        self.assertEqual(asked, [(self.PATH, 50 * self.GIB)])

    def test_the_page_is_handed_the_same_numbers(self):
        self._film()
        s = self._sup(disk_free=lambda folder: 20.0, remote_size=lambda nas, **_kw: 50 * self.GIB,
                      remote_picture=lambda nas, size, **_kw: 30 * self.GIB)
        self.assertIsNone(s.tick()[0])
        self.assertEqual(s.load_list()["items"][0]["lacks"]["room"], {"size": 50 * self.GIB, "picture": 30 * self.GIB, "held": 0.0})

    def test_a_picture_that_cannot_be_read_is_no_refusal(self):
        self._film()

        def broken(nas, size, **_kw):
            raise OSError("no")
        s = self._sup(disk_free=lambda folder: 161.0, remote_size=lambda nas, **_kw: 50 * self.GIB, remote_picture=broken)
        self.assertEqual(s.tick()[0], "pass1")

    def test_the_real_engine_hands_the_runner_the_disks_settle(self):
        import io as _io
        here = os.path.dirname(os.path.abspath(__file__))
        with _io.open(os.path.join(here, "dashboard", "server.py"), encoding="utf-8") as f:
            src = f.read()
        for handed in ("disk_settle=diskroom.settle", "remote_picture=transfer.picture"):
            self.assertIn(handed, src)

    def test_a_runner_not_handed_both_readers_asks_nothing(self):
        """Every other test in this file: none of them depends on this machine's free space."""
        self._film()
        self.assertEqual(self._sup(disk_free=lambda folder: 1.0).tick()[0], "pass1")


class TriesSettingTests(Harness):
    """"Tries before a film is set aside" (Visionary's "Retries before skipping", 2026-12-27)."""

    PATH = "/Media/a.mkv"

    def _failing(self, tries):
        import settings
        settings.set_settings({"download_attempts": tries}, settings.path_for(self.tmp))
        self._map("f1", "unscanned")
        self._queue((self.PATH, "f1", "PG"))
        s = self._sup()
        s._download = lambda p, into, abort=None: (False, os.path.join(into, "a.mkv"), "550 gone")
        return s

    def test_one_try_sets_the_film_aside_at_the_first_failure(self):
        s = self._failing(1)
        s.tick()
        self.assertIn("download failed once: 550 gone", s.parked()[self.PATH])

    def test_five_tries_means_five(self):
        s = self._failing(5)
        for n in range(1, 5):
            s.tick()
            self.assertEqual(s.parked(), {}, "try %d" % n)
            self.assertIn("attempt %d of 5" % n, s.pipeline_for(self.PATH)["waiting"]["reason"])
        s.tick()
        self.assertIn("download failed 5 times", s.parked()[self.PATH])

    def test_untouched_it_is_three_as_it_always_was(self):
        self._map("f1", "unscanned")
        self._queue((self.PATH, "f1", "PG"))
        s = self._sup()
        s._download = lambda p, into, abort=None: (False, os.path.join(into, "a.mkv"), "550 gone")
        for _ in range(runners.DOWNLOAD_ATTEMPTS - 1):
            s.tick()
        self.assertEqual(s.parked(), {})
        s.tick()
        self.assertIn("download failed 3 times", s.parked()[self.PATH])


class FreezeTests(unittest.TestCase):
    """procs.freeze under the AI pause (review 2026-12-27): three ways a "frozen" engine kept
    working or broke itself."""

    def tearDown(self):
        import procs
        procs.unfreeze()

    def _stopped(self, p, want=True, seconds=5.0):
        import time
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                _pid, st = os.waitpid(p.pid, os.WNOHANG | os.WUNTRACED | getattr(os, "WCONTINUED", 0))
                if _pid and os.WIFSTOPPED(st):
                    return True
                if _pid and not want:
                    return False
            except OSError:
                return False
            time.sleep(0.05)
        return False

    def test_a_child_started_while_frozen_is_frozen_too(self):
        """A pass between two children has nothing to stop; the NEXT ffmpeg it starts must not
        run free against the chat."""
        import procs
        import subprocess
        import sys
        import threading
        self.assertEqual(procs.freeze(), 0)
        self.assertTrue(procs.frozen())
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        stop = procs.watchdog(p, threading.Event())
        try:
            self.assertTrue(self._stopped(p), "a child registered while frozen kept running")
            self.assertGreaterEqual(procs.unfreeze(), 1)
            self.assertFalse(procs.frozen())
        finally:
            p.kill()
            stop()
            p.wait()

    def test_a_watchdog_without_an_abort_flag_still_registers_its_child(self):
        import procs
        import subprocess
        import sys
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        stop = procs.watchdog(p, None)
        try:
            self.assertGreaterEqual(procs.freeze(), 1)
            self.assertTrue(self._stopped(p), "a child with no abort flag was never frozen")
        finally:
            procs.unfreeze()
            p.kill()
            stop()
            p.wait()

    def test_a_timeout_does_not_run_while_the_child_is_frozen(self):
        """A frozen child makes no progress, so the seconds are not its fault: a 1.5 s limit must
        survive a 2 s freeze instead of killing a healthy step as "timed out"."""
        import procs
        import sys
        import threading
        import time

        def _thaw():
            time.sleep(2.0)
            procs.unfreeze()

        procs.freeze()
        threading.Thread(target=_thaw, daemon=True).start()
        t0 = time.time()
        # Half a second of work: a child that only prints can be over, on a busy machine, before
        # it is registered to be frozen (1 run in 60, 2026-12-28; it stopped a deploy's check).
        r = procs.run_capture([sys.executable, "-c", "import time; time.sleep(0.5); print('done')"],
                              timeout=1.5, poll=0.05)
        self.assertEqual(r.returncode, 0)
        self.assertIn("done", r.stdout)
        self.assertGreaterEqual(time.time() - t0, 1.9)
