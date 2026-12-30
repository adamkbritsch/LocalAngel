"""The work list and the ordering rule. The ordering IS the batch's shape, so it is tested directly."""

import json
import os
import shutil
import tempfile
import unittest

import worklist


def _maps(**states):
    """{fingerprint: segmap-ish} for the states under test."""
    return {fp: {"state": s} for fp, s in states.items()}


def _wl(*specs):
    wl = worklist.new_list()
    for path, fp, tier in specs:
        worklist.add(wl, path, tier)
        wl["items"][-1]["fingerprint"] = fp
    return wl


class CapacityTests(unittest.TestCase):
    def test_a_sixth_film_is_refused_and_says_why(self):
        """MAX_QUEUE is a constant, not a setting — the same call Visionary made for WARMUP_VIDEOS."""
        wl = worklist.new_list()
        for i in range(worklist.MAX_QUEUE):
            self.assertTrue(worklist.add(wl, "/Media/Movies/f%d.mkv" % i)[0])
        ok, why = worklist.add(wl, "/Media/Movies/sixth.mkv")
        self.assertFalse(ok)
        self.assertIn("constant, not a setting", why)

    def test_a_duplicate_is_refused(self):
        wl = worklist.new_list()
        worklist.add(wl, "/Media/Movies/a.mkv")
        self.assertEqual(worklist.add(wl, "/Media/Movies/a.mkv"), (False, "already in the queue"))

    def test_a_second_film_with_the_first_ones_file_name_waits_for_it(self):
        """The download, the scan's folder and all that is kept are found by that name: "S01E01.mkv" of
        two shows would have been one film (bug read 2026-12-29)."""
        wl = worklist.new_list()
        worklist.add(wl, "/TV/Paradise/S01E01.mkv")
        for other in ("/TV/Ironheart/S01E01.mkv", "/TV/Ironheart/S01E01.mp4", "/TV/Ironheart/s01e01.mkv"):
            ok, why = worklist.add(wl, other)
            self.assertFalse(ok)
            self.assertEqual(why, 'a film with the same file name is in the queue already (in "Paradise"); '
                                  'finish or remove that one first')
        self.assertTrue(worklist.add(wl, "/TV/Ironheart/S01E02.mkv")[0])
        worklist.remove(wl, "/TV/Paradise/S01E01.mkv")
        self.assertTrue(worklist.add(wl, "/TV/Ironheart/S01E01.mkv")[0])

    def test_removing_frees_a_slot(self):
        wl = worklist.new_list()
        for i in range(worklist.MAX_QUEUE):
            worklist.add(wl, "/f%d.mkv" % i)
        self.assertTrue(worklist.remove(wl, "/f0.mkv")[0])
        self.assertTrue(worklist.add(wl, "/new.mkv")[0])

    def test_removing_something_absent_is_a_clean_no(self):
        self.assertEqual(worklist.remove(worklist.new_list(), "/nope.mkv"),
                         (False, "not queued"))


class TierTests(unittest.TestCase):
    def test_the_tier_is_per_film(self):
        """A film is filtered TO a target tier, which is also how one source yields both a G and a
        PG-13 copy."""
        wl = worklist.new_list()
        worklist.add(wl, "/a.mkv", "G")
        worklist.add(wl, "/b.mkv", "PG-13")
        self.assertEqual([i["tier"] for i in wl["items"]], ["G", "PG-13"])

    def test_an_unknown_tier_falls_back_rather_than_being_stored(self):
        wl = worklist.new_list()
        worklist.add(wl, "/a.mkv", "NC-17")
        self.assertEqual(wl["items"][0]["tier"], "PG")

    def test_set_tier_refuses_an_unknown_one(self):
        wl = _wl(("/a.mkv", "f1", "PG"))
        self.assertFalse(worklist.set_tier(wl, "/a.mkv", "R")[0])
        self.assertEqual(wl["items"][0]["tier"], "PG")


class OrderingTests(unittest.TestCase):
    """Pass 1 drains the ENTIRE queue before any Pass 2 is picked up. That is what makes the review
    queue open all at once instead of trickling (user-dictated)."""

    def test_pass1_comes_before_pass2_even_when_pass2_is_earlier_in_the_list(self):
        wl = _wl(("/a.mkv", "f1", "PG"), ("/b.mkv", "f2", "PG"))
        maps = _maps(f1="ready_for_pass_2", f2="unscanned")
        kind, item = worklist.next_work(wl, maps)
        self.assertEqual(kind, "pass1")
        self.assertEqual(item["remote_path"], "/b.mkv")

    def test_pass2_is_taken_only_once_no_film_needs_pass1(self):
        wl = _wl(("/a.mkv", "f1", "PG"), ("/b.mkv", "f2", "PG"))
        maps = _maps(f1="ready_for_pass_2", f2="awaiting_review")
        kind, item = worklist.next_work(wl, maps)
        self.assertEqual(kind, "pass2")
        self.assertEqual(item["remote_path"], "/a.mkv")

    def test_a_film_with_no_map_is_unscanned_and_so_needs_pass1(self):
        wl = _wl(("/a.mkv", None, "PG"))
        kind, _i = worklist.next_work(wl, {})
        self.assertEqual(kind, "pass1")

    def test_a_film_awaiting_review_is_not_work(self):
        """It is waiting on a human, which is the one thing the runner cannot supply."""
        wl = _wl(("/a.mkv", "f1", "PG"))
        self.assertEqual(worklist.next_work(wl, _maps(f1="awaiting_review")), (None, None))
        self.assertTrue(worklist.is_idle(wl, _maps(f1="awaiting_review")))

    def test_a_running_film_is_not_offered_again(self):
        """Otherwise a supervisor restart would start a second render of the same film."""
        wl = _wl(("/a.mkv", "f1", "PG"))
        for running in ("pass1_running", "pass2_running"):
            self.assertEqual(worklist.next_work(wl, _maps(f1=running)), (None, None))

    def test_a_requeued_film_is_picked_up_again(self):
        wl = _wl(("/a.mkv", "f1", "PG"))
        self.assertEqual(worklist.next_work(wl, _maps(f1="pass1_queued"))[0], "pass1")
        self.assertEqual(worklist.next_work(wl, _maps(f1="pass2_queued"))[0], "pass2")

    def test_terminal_films_are_not_work(self):
        wl = _wl(("/a.mkv", "f1", "PG"))
        for s in ("done", "failed"):
            self.assertEqual(worklist.next_work(wl, _maps(f1=s)), (None, None))


class ReviewQueueTests(unittest.TestCase):
    def test_awaiting_review_keeps_queue_order(self):
        wl = _wl(("/a.mkv", "f1", "PG"), ("/b.mkv", "f2", "PG"), ("/c.mkv", "f3", "PG"))
        maps = _maps(f1="awaiting_review", f2="done", f3="awaiting_review")
        self.assertEqual([i["remote_path"] for i in worklist.awaiting_review(wl, maps)],
                         ["/a.mkv", "/c.mkv"])

    def test_counts_are_by_state(self):
        wl = _wl(("/a.mkv", "f1", "PG"), ("/b.mkv", "f2", "PG"))
        self.assertEqual(worklist.counts(wl, _maps(f1="done", f2="done")), {"done": 2})


class PruneTests(unittest.TestCase):
    def test_done_films_free_their_slot(self):
        wl = _wl(("/a.mkv", "f1", "PG"), ("/b.mkv", "f2", "PG"))
        dropped = worklist.prune_finished(wl, _maps(f1="done", f2="awaiting_review"))
        self.assertEqual([d["remote_path"] for d in dropped], ["/a.mkv"])
        self.assertEqual(len(wl["items"]), 1)

    def test_a_failed_film_is_NOT_pruned(self):
        """It is the one thing Adam most needs to still see; freeing its slot would hide it."""
        wl = _wl(("/a.mkv", "f1", "PG"))
        worklist.prune_finished(wl, _maps(f1="failed"))
        self.assertEqual(len(wl["items"]), 1)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip(self):
        wl = _wl(("/a.mkv", "f1", "G"))
        p = worklist.list_path(self.tmp)
        worklist.save(wl, p, now="2026-09-23T00:00:00Z")
        back, why = worklist.load(p)
        self.assertEqual(why, "loaded")
        self.assertEqual(back["items"][0]["tier"], "G")

    def test_a_truncated_list_starts_empty_rather_than_partial(self):
        p = worklist.list_path(self.tmp)
        with open(p, "w") as f:
            f.write('{"items": [{"remote')
        wl, why = worklist.load(p)
        self.assertEqual(wl["items"], [])
        self.assertIn("starting empty", why)

    def test_a_foreign_json_is_rejected(self):
        p = worklist.list_path(self.tmp)
        with open(p, "w") as f:
            json.dump({"hello": 1}, f)
        self.assertEqual(worklist.load(p)[0]["items"], [])

    def test_a_missing_file_is_an_empty_list_not_an_error(self):
        wl, _why = worklist.load(os.path.join(self.tmp, "nope.json"))
        self.assertEqual(wl["items"], [])

    def test_saving_is_atomic(self):
        import inspect
        self.assertIn("os.replace", inspect.getsource(worklist.save))

    def test_the_module_is_not_called_queue(self):
        """`queue.py` here would shadow the standard library's queue module for every sibling, and
        the failure would surface at import time in something unrelated."""
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(worklist.__file__),
                                                     "queue.py")))



class RetryTests(unittest.TestCase):
    def test_a_pre_map_failure_is_cleared_and_picked_again(self):
        wl = worklist.new_list()
        worklist.add(wl, "/M/a.mkv", "PG")
        wl["items"][0]["failed"] = "extract failed"
        wl["items"][0]["note"] = "failed: extract failed"
        self.assertEqual(worklist.state_of(wl["items"][0], {}), "failed")
        ok, _why = worklist.retry(wl, "/M/a.mkv")
        self.assertTrue(ok)
        self.assertEqual(worklist.state_of(wl["items"][0], {}), "unscanned")

    def test_a_film_that_did_not_fail_is_left_alone(self):
        wl = worklist.new_list()
        worklist.add(wl, "/M/a.mkv", "PG")
        self.assertEqual(worklist.retry(wl, "/M/a.mkv"), (False, "not failed"))


class DecideFirstTests(unittest.TestCase):
    """User-dictated 2026-12-27: "the deciding happens before everything, then all the processing
    happens until it spits out the final file." A film with a VidAngel list waits for its choices
    BEFORE it is downloaded; once it has them it goes straight through, scan then render."""

    def _item(self, wl, path):
        return next(i for i in wl["items"] if i["remote_path"] == path)

    def test_a_new_film_has_no_choices_and_is_not_held(self):
        """Held only once the lookup says there is something to choose: a film queued by an older
        engine, or one whose lookup never ran, is scanned as before."""
        wl = _wl(("/M/a.mkv", None, "PG"))
        self.assertEqual((wl["items"][0]["plan"], wl["items"][0]["decide"]), (None, None))
        self.assertFalse(worklist.needs_decision(wl["items"][0]))

    def test_a_film_waits_while_vidangel_is_asked_and_while_its_list_is_unanswered(self):
        wl = _wl(("/M/a.mkv", None, "PG"))
        for value, held in (("checking", True), ("needed", True), ("none", False)):
            self.assertEqual(worklist.set_decide(wl, "/M/a.mkv", value), (True, "recorded"))
            self.assertEqual(worklist.needs_decision(wl["items"][0]), held, value)
        self.assertFalse(worklist.set_decide(wl, "/M/a.mkv", "maybe")[0])
        self.assertEqual(worklist.set_decide(wl, "/M/zzz.mkv", "none"), (False, "not queued"))

    def test_choosing_releases_it_and_an_empty_plan_is_a_choice(self):
        wl = _wl(("/M/a.mkv", None, "PG"))
        worklist.set_decide(wl, "/M/a.mkv", "needed")
        self.assertTrue(worklist.set_plan(wl, "/M/a.mkv", {"groups": {}, "tags": {}})[0])
        self.assertFalse(worklist.needs_decision(wl["items"][0]))
        self.assertFalse(worklist.set_plan(wl, "/M/a.mkv", "mute it all")[0])
        self.assertEqual(worklist.set_plan(wl, "/M/zzz.mkv", {}), (False, "not queued"))
        self.assertTrue(worklist.set_plan(wl, "/M/a.mkv", None)[0])
        self.assertTrue(worklist.needs_decision(wl["items"][0]))

    def test_an_undecided_film_is_not_scanned_and_does_not_block_the_one_behind_it(self):
        wl = _wl(("/M/a.mkv", None, "PG"), ("/M/b.mkv", None, "PG"))
        worklist.set_decide(wl, "/M/a.mkv", "needed")
        kind, item = worklist.next_work(wl, {})
        self.assertEqual((kind, item["remote_path"]), ("pass1", "/M/b.mkv"))
        self.assertEqual([i["remote_path"] for i in worklist.awaiting_decision(wl, {})],
                         ["/M/a.mkv"])
        worklist.set_decide(wl, "/M/b.mkv", "checking")
        self.assertEqual(worklist.next_work(wl, {}), (None, None))

    def test_a_decided_film_renders_before_the_next_film_is_scanned(self):
        """Its download is still on disk; scanning another first would mean fetching it twice."""
        wl = _wl(("/M/a.mkv", "fa", "PG"), ("/M/b.mkv", None, "PG"))
        worklist.set_plan(wl, "/M/a.mkv", {"groups": {}, "tags": {}})
        kind, item = worklist.next_work(wl, _maps(fa="ready_for_pass_2"))
        self.assertEqual((kind, item["remote_path"]), ("pass2", "/M/a.mkv"))

    def test_a_film_that_was_reviewed_by_hand_keeps_the_batch_shape(self):
        """Every scan before any render, so the review queue opens all at once."""
        wl = _wl(("/M/a.mkv", "fa", "PG"), ("/M/b.mkv", None, "PG"))
        kind, item = worklist.next_work(wl, _maps(fa="ready_for_pass_2"))
        self.assertEqual((kind, item["remote_path"]), ("pass1", "/M/b.mkv"))

    def test_a_film_already_scanned_is_not_waiting_for_choices(self):
        wl = _wl(("/M/a.mkv", "fa", "PG"))
        worklist.set_decide(wl, "/M/a.mkv", "needed")
        self.assertEqual(worklist.awaiting_decision(wl, _maps(fa="awaiting_review")), [])


class UnreadableListTests(unittest.TestCase):
    """The films and their switches are chosen by hand and are in no other file."""

    def test_a_list_that_cannot_be_read_is_kept_when_the_next_one_is_written(self):
        for text in ('{"items": [{"remote_path": "/m/Drive', '{"schema": 99, "items": []}', "[]", ""):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "queue.json")
                with open(path, "w") as f:
                    f.write(text)
                for _again in range(2):                  # asked for twice, kept once
                    wl, _why = worklist.load(path)
                self.assertEqual(wl["items"], [])
                worklist.save(wl, path)
                kept = [n for n in os.listdir(d) if n != "queue.json"]
                self.assertEqual(len(kept), 1, kept)
                with open(os.path.join(d, kept[0])) as f:
                    self.assertEqual(f.read(), text)
                self.assertEqual(worklist.load(path)[1], "loaded")

    def test_a_list_the_disk_will_not_give_is_kept_too(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "queue.json")
            worklist.save({"items": [worklist.new_item("/m/Drive (2011).mkv")]}, path)
            os.chmod(path, 0)
            wl, why = worklist.load(path)
            self.assertIn("kept as", why)
            worklist.save(wl, path)
            kept = [n for n in os.listdir(d) if n != "queue.json"]
            os.chmod(os.path.join(d, kept[0]), 0o600)
            self.assertEqual(len(worklist.load(os.path.join(d, kept[0]))[0]["items"]), 1)

    def test_no_list_yet_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as d:
            worklist.load(os.path.join(d, "queue.json"))
            self.assertEqual(os.listdir(d), [])


class ActiveTests(unittest.TestCase):
    """Each film's own switch, and whose turn it is (decided 2026-12-29)."""

    def setUp(self):
        self.wl = worklist.new_list()
        for name in "abc":
            worklist.add(self.wl, "/M/%s.mkv" % name)
            self.wl["items"][-1].update(plan={}, fingerprint=name)
        self.maps = {}

    def names(self):
        return "".join(i["fingerprint"] for i in worklist.lined_up(self.wl))

    def test_a_film_that_was_only_added_is_not_active(self):
        self.assertEqual((self.names(), worklist.on_turn(self.wl, {})), ("", None))
        self.assertFalse(worklist.active({"plan": {}}), "nor one from a queue file from before")

    def test_the_order_is_the_lists_behind_the_one_taken_up(self):
        for name in "cab":
            self.assertTrue(worklist.switch(self.wl, "/M/%s.mkv" % name, True))
        self.assertEqual(self.names(), "abc")
        self.assertTrue(worklist.take_up(self.wl, "/M/c.mkv"))
        self.assertEqual(self.names(), "cab")
        worklist.take_up(self.wl, "/M/b.mkv")
        self.assertEqual(self.names(), "bac", "one film has the turn")
        worklist.switch(self.wl, "/M/b.mkv", False)
        worklist.switch(self.wl, "/M/b.mkv", True)
        self.assertEqual(self.names(), "abc", "stopped and activated again it is in line like any other")
        worklist.switch(self.wl, "/M/a.mkv", False)
        self.assertFalse(worklist.take_up(self.wl, "/M/a.mkv"))
        self.assertFalse(worklist.switch(self.wl, "/M/gone.mkv", True))

    def test_a_pass_that_was_begun_and_did_not_end_is_counted(self):
        """What the engine itself was brought down in: nothing else is left of it to tell."""
        a = self.wl["items"][0]
        worklist.switch(self.wl, "/M/a.mkv", True)
        for n in (1, 2, 3):
            worklist.take_up(self.wl, "/M/a.mkv")
            self.assertEqual(worklist.went_down(a), n - 1, "the pass that runs now is not one")
        self.assertTrue(worklist.ended(self.wl, "/M/a.mkv"))
        self.assertFalse(worklist.ended(self.wl, "/M/a.mkv"))
        self.assertEqual((worklist.went_down(a), worklist.went_down(None)), (0, 0))
        worklist.take_up(self.wl, "/M/a.mkv")
        worklist.take_up(self.wl, "/M/a.mkv")
        worklist.switch(self.wl, "/M/a.mkv", True)
        self.assertEqual(worklist.went_down(a), 0, "Activate begins anew")

    def test_whose_turn_it_is(self):
        for name in "ab":
            worklist.switch(self.wl, "/M/%s.mkv" % name, True)
        self.assertEqual(worklist.on_turn(self.wl, {})["fingerprint"], "a")
        self.assertEqual(worklist.on_turn(self.wl, {}, aside=("/M/a.mkv",))["fingerprint"], "b")
        self.assertEqual(worklist.on_turn(self.wl, {"a": {"state": "pass2_running"}})["fingerprint"], "b")
        self.wl["items"][0].update(plan=None, decide="checking")
        self.assertEqual(worklist.on_turn(self.wl, {})["fingerprint"], "b")

    def test_what_is_finished_or_failed_switches_itself_off(self):
        for name in "abc":
            worklist.switch(self.wl, "/M/%s.mkv" % name, True)
        maps = {"a": {"state": "done"}, "b": {"state": "pass2_running"}, "c": {"state": "failed"}}
        self.assertEqual(worklist.settle(self.wl, maps), ["/M/a.mkv", "/M/c.mkv"])
        self.assertEqual(self.names(), "b", "a pass that was cut off is put back in line, not switched off")
        self.assertEqual(worklist.settle(self.wl, {}), [])

if __name__ == "__main__":
    unittest.main()
