"""The live pipeline record. Each test names what the app would have shown wrong without it."""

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
        self.assertEqual(p["steps"][0]["status"], "done")
        self.assertEqual(p["waiting"]["reason"], "NAS not answering")


if __name__ == "__main__":
    unittest.main()
