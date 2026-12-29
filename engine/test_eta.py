"""The remaining-time model (eta.py) and how progress.tick puts it on every running step.

Each test names what the app would have shown wrong without it.
"""

import unittest

import eta
import progress as pg


class SampleGateTests(unittest.TestCase):
    def test_a_long_gap_is_a_hold_not_a_rate(self):
        """A download held twenty minutes by a Plex stream: the naive rate prices that hold into
        every ETA after it, forever."""
        self.assertFalse(eta.accept_sample(0, eta.MAX_IDLE_TICK + 1))
        self.assertTrue(eta.accept_sample(0, eta.MAX_IDLE_TICK))

    def test_time_that_goes_back_or_still_is_not_a_rate(self):
        self.assertFalse(eta.accept_sample(-5, 3.0))   # a corrected total or a restart
        self.assertFalse(eta.accept_sample(100, 0.0))  # same clock twice
        self.assertFalse(eta.accept_sample(100, -1.0))


class RateBankTests(unittest.TestCase):
    def test_the_first_report_anchors_and_is_not_a_rate(self):
        bank = eta.new_bank()
        self.assertFalse(eta.feed(bank, 0, 0.0))
        self.assertEqual((bank["work"], bank["seconds"]), (0.0, 0.0))

    def test_a_rejected_sample_re_anchors_so_the_next_interval_starts_clean(self):
        bank = eta.new_bank()
        eta.feed(bank, 100, 0.0)
        eta.feed(bank, 200, 30.0)      # banked: 100 frames over 30 s
        eta.feed(bank, 200, 900.0)     # a hold: rejected, re-anchored at 900
        eta.feed(bank, 300, 910.0)     # measured from 900, not from 0
        self.assertEqual((bank["work"], bank["seconds"], bank["done"]), (200.0, 40.0, 300))

    def test_no_rate_until_two_minutes_of_moving(self):
        bank = eta.new_bank()
        bank.update({"work": 1200.0, "seconds": eta.MIN_EVIDENCE_SECONDS - 1})
        self.assertIsNone(eta.rate(bank))
        bank["seconds"] = eta.MIN_EVIDENCE_SECONDS
        self.assertAlmostEqual(eta.rate(bank), 10.0)

    def test_the_rate_is_total_work_over_total_seconds_not_a_mean_of_speeds(self):
        """A hard scene decodes slowly and an easy one fast: averaging the two report speeds is
        optimistic (Jensen); the banked rate weights by time."""
        bank = eta.new_bank()
        bank.update({"work": 1000.0 + 3000.0, "seconds": 100.0 + 100.0})
        self.assertAlmostEqual(eta.rate(bank), 4000.0 / 200.0)


class EtaTests(unittest.TestCase):
    def _bank(self, work, seconds):
        b = eta.new_bank()
        b.update({"work": work, "seconds": seconds})
        return b

    def test_a_live_step_near_the_end_never_says_zero(self):
        self.assertAlmostEqual(eta.eta_seconds(self._bank(1000.0, 150.0), 3995, 4000),
                               eta.TAIL_MIN_SECS)

    def test_no_eta_once_the_step_is_done_or_the_evidence_is_thin(self):
        self.assertIsNone(eta.eta_seconds(self._bank(1000.0, 150.0), 4000, 4000))
        self.assertIsNone(eta.eta_seconds(self._bank(100.0, eta.MIN_EVIDENCE_SECONDS - 1), 0, 4000))


class StepEtaTests(unittest.TestCase):
    def test_a_hold_does_not_price_itself_into_every_eta_after_it(self):
        """The incident this port answers: ten minutes of hold mid-detect made the ETA grow by
        those ten minutes and stay there, because the old estimate was elapsed-based."""
        p = pg.new()
        pg.begin(p, "detect", 0.0)
        done = 0
        for i in range(1, 21):                      # 10 frames/s for 200 s
            done += 100
            pg.tick(p, "detect", done, 4000, float(i * 10))
        pg.tick(p, "detect", done, 4000, 800.0)     # ten-minute hold, then re-anchor
        done += 100
        pg.tick(p, "detect", done, 4000, 810.0)
        s = pg.running(p)
        self.assertAlmostEqual(s["eta_seconds"], 190.0, delta=1.0)  # 1900 left at the banked 10/s
        # The naive estimate over the same reports would have said ~733 s: hold included.

    def test_a_step_shows_an_eta_from_its_first_report(self):
        """Until the bank has two minutes of evidence the naive extrapolation stands in — Adam
        asked for an ETA on every step, not one that appears mid-step."""
        p = pg.new()
        pg.begin(p, "detect", 0.0)
        pg.tick(p, "detect", 1000, 4000, 100.0)
        self.assertAlmostEqual(pg.running(p)["eta_seconds"], 300.0)

    def test_what_an_earlier_run_had_done_is_not_this_runs_speed(self):
        """Found 2026-12-29: a download that went on from its half said "9 s left" for its last three
        minutes and more, since the half that was there counted as made in the seconds just gone."""
        p = pg.new()
        pg.begin(p, "fetch", 0.0)
        pg.tick(p, "fetch", 20.0e9, 40e9, 0.5)
        pg.tick(p, "fetch", 20.95e9, 40e9, 10.0)             # 100 MB/s
        self.assertAlmostEqual(pg.running(p)["eta_seconds"], 190.5, delta=1.0)

    def test_a_step_that_knows_its_work_is_timed_by_the_work(self):
        """The render's pieces are not alike: a copied one takes seconds, an encoded one minutes. By
        their number Pulp Fiction's picture had 43% of its real time left, at the median."""
        p = pg.new()
        pg.begin(p, "render", 0.0)
        pg.tick(p, "render", 60, 65, 100.0, work=(1000.0, 50.0, 6000.0))
        self.assertAlmostEqual(pg.running(p)["eta_seconds"], 300.0)
        pg.tick(p, "render", 61, 65, 900.0, work=(0.0, 0.0, 6000.0))     # nothing made in this run yet
        self.assertNotIn("eta_seconds", pg.running(p))
        pg.tick(p, "render", 64, 65, 901.0, work=(1000.0, 50.0, 1.0))
        self.assertAlmostEqual(pg.running(p)["eta_seconds"], eta.TAIL_MIN_SECS)

    def test_begin_starts_a_fresh_bank(self):
        """Samples from an earlier run of the same step must not price the new one."""
        p = pg.new()
        pg.begin(p, "detect", 0.0)
        pg.tick(p, "detect", 100, 4000, 10.0)
        self.assertIn("eta_bank", pg.running(p))
        pg.begin(p, "detect", 500.0)
        self.assertNotIn("eta_bank", pg.running(p))

    def test_the_app_never_sees_the_rate_bank(self):
        p = pg.new()
        pg.begin(p, "download", 0.0)
        pg.tick(p, "download", 10, 100, 5.0)
        dl = [s for s in pg.view(p)["steps"] if s["key"] == "download"][0]
        self.assertNotIn("eta_bank", dl)
        self.assertIn("eta_seconds", dl)


if __name__ == "__main__":
    unittest.main()