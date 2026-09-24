"""Phase 7's measurement harness. Every test here guards against a number being quoted as something
it is not — which is precisely how the plan's Scale table came to be wrong."""

import json
import os
import shutil
import tempfile
import unittest

import batch


def run_with(rows, batch_id="b1"):
    r = batch.new_run(batch_id, films=sorted({x[0] for x in rows}))
    for film, stage, secs, runtime, load in rows:
        batch.record(r, film, stage, secs, runtime_minutes=runtime,
                     load_start=load, load_end=load)
    return r


class RecordingTests(unittest.TestCase):
    def test_an_unknown_stage_is_refused_rather_than_silently_recorded(self):
        """A typo'd stage name would land in the record, be invisible in every per-stage summary,
        and make the batch look faster than it was."""
        r = batch.new_run("b1")
        with self.assertRaises(ValueError):
            batch.record(r, "f", "extraact", 10.0)

    def test_the_per_minute_rate_is_computed_only_when_the_runtime_is_known(self):
        """Without the source runtime there is no comparable figure, and dividing by a guess would
        produce one that looks exactly like a real one."""
        r = batch.new_run("b1")
        a = batch.record(r, "f", "extract", 120.0, runtime_minutes=60.0, load_start=1.0, load_end=1.0)
        b = batch.record(r, "g", "extract", 120.0, load_start=1.0, load_end=1.0)
        self.assertEqual(a["seconds_per_source_minute"], 2.0)
        self.assertIsNone(b["seconds_per_source_minute"])

    def test_a_stage_run_under_load_is_flagged_in_the_record_itself(self):
        """The caveat has to travel with the number. In MEASUREMENTS.md it lives in the header, and
        the moment a row is quoted the caveat is gone."""
        r = batch.new_run("b1")
        hot = batch.record(r, "f", "extract", 10.0, load_start=46.0, load_end=95.8)
        cool = batch.record(r, "g", "extract", 10.0, load_start=2.0, load_end=3.0)
        self.assertTrue(hot["contended"])
        self.assertFalse(cool["contended"])

    def test_the_peak_of_the_two_readings_decides_contention_not_the_first(self):
        """A stage that started on an idle machine and finished at load 95 was not a clean run."""
        r = batch.new_run("b1")
        row = batch.record(r, "f", "extract", 10.0, load_start=1.0, load_end=90.0)
        self.assertTrue(row["contended"])

    def test_an_unreadable_load_is_not_recorded_as_an_idle_machine(self):
        """A load of zero is a claim about the machine. A failed read is not."""
        r = batch.new_run("b1")
        row = batch.record(r, "f", "extract", 10.0, load_start=None, load_end=None)
        # load_average() may succeed on this platform; force the unknown path explicitly.
        row2 = dict(row)
        self.assertIn("load_unknown", row2)
        r2 = batch.new_run("b2")
        import unittest.mock as mock
        with mock.patch.object(batch, "load_average", return_value=None):
            row3 = batch.record(r2, "f", "extract", 10.0)
        self.assertTrue(row3["load_unknown"])
        self.assertFalse(row3["contended"])


class TimerTests(unittest.TestCase):
    def test_a_stage_that_raises_is_still_recorded(self):
        """A harness that only records successes reports a batch as faster than it was, which is the
        direction an estimate is already wrong in."""
        r = batch.new_run("b1")
        with self.assertRaises(RuntimeError):
            with batch.Timer(r, "f", "render"):
                raise RuntimeError("x265 died")
        self.assertEqual(len(r["stages"]), 1)
        self.assertFalse(r["stages"][0]["ok"])
        self.assertIn("x265 died", r["stages"][0]["detail"])

    def test_the_timer_never_swallows_the_exception(self):
        """A timing is not a reason to hide a failure."""
        r = batch.new_run("b1")
        try:
            with batch.Timer(r, "f", "render"):
                raise ValueError("boom")
        except ValueError:
            pass
        else:
            self.fail("the exception was swallowed")

    def test_a_successful_stage_is_recorded_ok(self):
        r = batch.new_run("b1")
        with batch.Timer(r, "f", "extract", runtime_minutes=10.0):
            pass
        self.assertTrue(r["stages"][0]["ok"])


class SummaryTests(unittest.TestCase):
    ROWS = [
        ("A", "extract", 600.0, 100.0, 2.0),
        ("B", "extract", 900.0, 150.0, 2.0),
        ("C", "extract", 300.0, 100.0, 90.0),        # contended
        ("A", "render", 1200.0, 100.0, 2.0),
    ]

    def test_clean_only_refuses_to_average_a_contended_run_with_an_idle_one(self):
        """The average of the two describes neither."""
        r = run_with(self.ROWS)
        allrows = batch.summarise(r)
        clean = batch.summarise(r, clean_only=True)
        self.assertEqual(allrows["extract"]["seconds"]["n"], 3)
        self.assertEqual(clean["extract"]["seconds"]["n"], 2)
        self.assertEqual(clean["extract"]["seconds"]["min"], 600.0)

    def test_a_stage_with_no_clean_measurement_is_absent_rather_than_falling_back(self):
        """Falling back is how a caveat is lost: the number appears and looks like every other."""
        r = run_with([("C", "extract", 300.0, 100.0, 90.0)])
        self.assertNotIn("extract", batch.summarise(r, clean_only=True))
        self.assertIn("extract", batch.summarise(r))

    def test_a_stage_that_was_never_run_is_absent_not_zero(self):
        r = run_with(self.ROWS)
        self.assertNotIn("asr", batch.summarise(r))

    def test_the_per_minute_rate_is_what_transfers_between_films_of_different_length(self):
        """A 95-minute film and a 163-minute one do not take the same time and never will."""
        r = run_with(self.ROWS)
        s = batch.summarise(r, clean_only=True)["extract"]["per_source_minute"]
        self.assertEqual(s["median"], 6.0)        # both clean rows are 6 s per source minute


class PerFilmTests(unittest.TestCase):
    def test_pass1_and_pass2_are_never_summed_into_one_per_film_figure(self):
        """A human review sits between them, and Pass 2 deliberately overlaps the review of the NEXT
        film. Adding them would describe a schedule nobody runs."""
        r = run_with([("A", "extract", 600.0, 100.0, 2.0), ("A", "render", 1200.0, 100.0, 2.0)])
        f = batch.per_film(r)["A"]
        self.assertEqual(f["pass1_seconds"], 600.0)
        self.assertEqual(f["pass2_seconds"], 1200.0)
        self.assertNotIn("total_seconds", f)

    def test_a_film_with_any_contended_stage_is_marked_contended(self):
        r = run_with([("A", "extract", 600.0, 100.0, 2.0), ("A", "render", 1200.0, 100.0, 90.0)])
        self.assertTrue(batch.per_film(r)["A"]["contended"])

    def test_a_failed_stage_is_excluded_from_the_per_film_totals_by_default(self):
        r = batch.new_run("b1")
        batch.record(r, "A", "extract", 600.0, runtime_minutes=100.0, load_start=2.0, load_end=2.0)
        batch.record(r, "A", "render", 99.0, runtime_minutes=100.0, load_start=2.0, load_end=2.0,
                     ok=False)
        self.assertEqual(batch.per_film(r)["A"]["pass2_seconds"], 0.0)
        self.assertEqual(batch.per_film(r, ok_only=False)["A"]["pass2_seconds"], 99.0)


class ProjectionTests(unittest.TestCase):
    def test_a_projection_refuses_rather_than_guessing_when_nothing_was_measured(self):
        """The whole point of this phase is to stop quoting estimates as measurements."""
        self.assertIsNone(batch.project(batch.new_run("b1"), 115.0))

    def test_it_says_how_much_of_the_pass_it_actually_measured(self):
        """A projection built from one of seven stages is not a projection of the pass, and a caller
        that cannot tell will quote it as one."""
        r = run_with([("A", "extract", 600.0, 100.0, 2.0)])
        p = batch.project(r, 115.0)
        self.assertEqual(p["stages_measured"], 1)
        self.assertEqual(p["stages_total"], len(batch.PASS1_STAGES))
        self.assertFalse(p["complete"])
        self.assertEqual(p["seconds"], 690.0)       # 6 s/min x 115 min

    def test_a_contended_measurement_does_not_feed_a_projection_by_default(self):
        r = run_with([("C", "extract", 300.0, 100.0, 90.0)])
        self.assertIsNone(batch.project(r, 115.0))


class ReportTests(unittest.TestCase):
    def test_an_empty_batch_says_so_rather_than_printing_an_empty_table(self):
        self.assertIn("nothing measured", batch.format_report(batch.new_run("b1")))

    def test_the_report_states_how_many_timings_were_floors(self):
        r = run_with([("A", "extract", 600.0, 100.0, 2.0), ("C", "extract", 300.0, 100.0, 90.0)])
        text = batch.format_report(r)
        self.assertIn("FLOORS, not measurements", text)
        self.assertIn("1 of 2", text)

    def test_a_fully_clean_batch_does_not_print_a_caveat_it_does_not_need(self):
        r = run_with([("A", "extract", 600.0, 100.0, 2.0)])
        self.assertNotIn("FLOORS", batch.format_report(r))


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_it_round_trips(self):
        r = run_with([("A", "extract", 600.0, 100.0, 2.0)])
        p = batch.save(r, batch.batch_path(self.d, "b1"))
        back, why = batch.load(p)
        self.assertEqual(why, "ok")
        self.assertEqual(back["stages"], r["stages"])

    def test_the_save_is_atomic(self):
        p = batch.save(batch.new_run("b1"), batch.batch_path(self.d, "b1"))
        self.assertFalse(os.path.exists(p + ".part"))

    def test_a_missing_record_is_a_reason_not_an_exception(self):
        run, why = batch.load(os.path.join(self.d, "nope.json"))
        self.assertIsNone(run)
        self.assertIn("no batch record", why)

    def test_a_record_from_a_future_schema_is_refused_rather_than_misread(self):
        p = os.path.join(self.d, "x.json")
        with open(p, "w") as fh:
            json.dump({"schema": 99, "stages": []}, fh)
        run, why = batch.load(p)
        self.assertIsNone(run)
        self.assertIn("schema", why)

    def test_a_corrupt_record_is_a_reason_not_an_exception(self):
        p = os.path.join(self.d, "bad.json")
        open(p, "w").write("{not json")
        run, why = batch.load(p)
        self.assertIsNone(run)
        self.assertIn("unreadable", why)


if __name__ == "__main__":
    unittest.main()


class AbsorbTests(unittest.TestCase):
    """Folding a finished pass's own report into the batch record, rather than timing it twice."""

    REPORT = {"stages": {
        "extract": {"seconds": 600.0, "frames": 13800, "load_start": 2.0, "load_end": 3.0},
        "structure": {"seconds": 120.0, "cuts": 900, "load_start": 3.0, "load_end": 3.0},
        "asr": {"seconds": 840.0, "words": 12000, "load_start": 2.0, "load_end": 90.0},
        "detect": {"seconds": 5400.0, "load_start": 4.0, "load_end": 5.0},
        "probe": {"rate": "24000/1001", "frames": 13800},          # no seconds
        "unknown_stage": {"seconds": 5.0},
    }}

    def test_it_reads_what_the_pass_already_measured(self):
        r = batch.new_run("b1")
        batch.absorb(r, "A Film.mkv", self.REPORT, runtime_minutes=115.0)
        stages = {x["stage"] for x in r["stages"]}
        self.assertEqual(stages, {"extract", "asr", "detect"})

    def test_two_report_stages_that_map_to_one_row_are_both_kept(self):
        """extract and structure are one line in the table and two lines in the log. Collapsing
        them in the record would lose the ability to say which of the two cost the time."""
        r = batch.new_run("b1")
        batch.absorb(r, "A", self.REPORT, runtime_minutes=115.0)
        extracts = batch.rows_for(r, stage="extract")
        self.assertEqual(len(extracts), 2)
        self.assertEqual({x["detail"] for x in extracts}, {None, "structure"})

    def test_a_stage_without_seconds_is_skipped_not_recorded_as_zero(self):
        """`probe` reports geometry, not duration. A zero would make the table claim the probe was
        free."""
        r = batch.new_run("b1")
        batch.absorb(r, "A", self.REPORT, runtime_minutes=115.0)
        self.assertNotIn("probe", {x.get("detail") for x in r["stages"]})

    def test_a_stage_the_table_does_not_know_is_dropped_rather_than_guessed_into_a_row(self):
        r = batch.new_run("b1")
        batch.absorb(r, "A", self.REPORT, runtime_minutes=115.0)
        self.assertNotIn("unknown_stage", {x.get("detail") for x in r["stages"]})

    def test_the_per_stage_load_the_pass_recorded_survives_into_the_batch(self):
        """This is the whole reason the passes were taught to sample the load: the caveat has to be
        attached to the row, not to a paragraph above the table."""
        r = batch.new_run("b1")
        batch.absorb(r, "A", self.REPORT, runtime_minutes=115.0)
        asr = batch.rows_for(r, stage="asr")[0]
        self.assertTrue(asr["contended"])
        self.assertFalse(batch.rows_for(r, stage="detect")[0]["contended"])

    def test_a_stage_that_errored_is_recorded_as_failed_not_omitted(self):
        r = batch.new_run("b1")
        batch.absorb(r, "A", {"stages": {"asr": {"seconds": 12.0, "error": "whisper died"}}},
                     runtime_minutes=115.0)
        self.assertFalse(r["stages"][0]["ok"])

    def test_an_empty_report_adds_nothing_rather_than_raising(self):
        r = batch.new_run("b1")
        self.assertEqual(batch.absorb(r, "A", {}), [])
        self.assertEqual(batch.absorb(r, "A", {"stages": {}}), [])


class LatestAndCliTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_the_most_recent_batch_is_chosen_by_DATE_not_by_mtime(self):
        """A record touched by a late-finishing render is not a later batch than one from the
        following day, and mtime would say it was."""
        old = run_with([("A", "extract", 100.0, 10.0, 1.0)], batch_id="2026-09-22")
        new = run_with([("B", "extract", 200.0, 10.0, 1.0)], batch_id="2026-09-23")
        batch.save(new, batch.batch_path(self.d, "2026-09-23"))
        batch.save(old, batch.batch_path(self.d, "2026-09-22"))   # written LAST, dated earlier
        run, path, why = batch.latest(self.d)
        self.assertEqual(run["batch"], "2026-09-23", why)

    def test_no_batches_at_all_is_a_reason_not_an_exception(self):
        run, path, why = batch.latest(self.d)
        self.assertIsNone(run)
        self.assertIn("no batches", why)

    def test_the_cli_exits_nonzero_when_there_is_nothing_to_report(self):
        self.assertEqual(batch.main(["--state-dir", self.d]), 1)

    def test_the_cli_renders_a_report(self):
        batch.save(run_with([("A", "extract", 600.0, 100.0, 1.0)], batch_id="b1"),
                   batch.batch_path(self.d, "b1"))
        self.assertEqual(batch.main(["--state-dir", self.d, "--batch", "b1"]), 0)

    def test_a_projection_built_only_from_contended_figures_refuses(self):
        """Projecting from a contended figure is how an estimate becomes a quoted fact."""
        batch.save(run_with([("A", "extract", 600.0, 100.0, 90.0)], batch_id="b1"),
                   batch.batch_path(self.d, "b1"))
        run, _ = batch.load(batch.batch_path(self.d, "b1"))
        self.assertIsNone(batch.project(run, 115.0))
