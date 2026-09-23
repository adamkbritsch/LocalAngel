"""The audio corroboration layer. Several of these exist because the alternative behaviour would
produce confident numbers about nothing."""

import unittest

import numpy as np

import audioset


def _matrix(windows=10, classes=527):
    return np.zeros((windows, classes), dtype=np.float32)


class ActivationTests(unittest.TestCase):
    def test_no_activation_is_applied_anywhere(self):
        """CED's output tensor is NAMED `logits` and is not logits — measured 2026-09-23 it arrives
        in [0, 1] with the sigmoid already inside the graph. Applying another one turns a gunshot
        probability of 0.00003 into 0.5000, above any sensible threshold, so every second of a
        sitcom would corroborate gunfire."""
        import inspect
        import sys
        sys.path.insert(0, __import__("os").path.expanduser("~/discretion/worker/lib"))
        src = inspect.getsource(audioset)
        self.assertNotIn("exp(", src)
        self.assertNotIn("sigmoid", src.replace("sigmoid already applied", "")
                                       .replace("the sigmoid already inside", ""))


class LabelTests(unittest.TestCase):
    def test_the_ids_are_the_ones_the_model_actually_ships(self):
        """Read off mispeech/ced-base's own config.json id2label, never guessed."""
        self.assertEqual(audioset.GUNFIRE[427], "Gunshot")
        self.assertEqual(audioset.GUNFIRE[426], "Explosion")
        self.assertEqual(audioset.DISTRESS[14], "Screaming")
        self.assertEqual(audioset.IMPACT[443], "Shatter")

    def test_fireworks_is_deliberately_excluded(self):
        """Acoustically close to gunfire, and a celebration scene is exactly the false positive that
        would make this feel broken — the visual side cannot be relied on to veto it."""
        for group in (audioset.GUNFIRE, audioset.IMPACT, audioset.DISTRESS):
            self.assertNotIn(432, group)

    def test_sirens_and_baby_cries_are_not_violence(self):
        every = set(audioset.GUNFIRE) | set(audioset.IMPACT) | set(audioset.DISTRESS)
        for sid in (323, 324, 396, 397, 22, 23):
            self.assertNotIn(sid, every)

    def test_gore_is_corroborated_only_by_distress(self):
        """A wound makes no sound. Gunfire near a wound says nothing about the wound."""
        self.assertEqual(set(audioset.CORROBORATES["gore"]), set(audioset.DISTRESS))

    def test_label_name_covers_every_group_and_nothing_else(self):
        self.assertEqual(audioset.label_name(427), "Gunshot")
        self.assertEqual(audioset.label_name(467), "Slap")
        self.assertIsNone(audioset.label_name(0))          # Speech


class WindowTests(unittest.TestCase):
    def test_windows_convert_through_the_rational_rate(self):
        a, b = audioset.window_frames(0, "24000/1001")
        self.assertEqual(a, 0)
        self.assertEqual(b, 48)                            # 2.0 s at 23.976 fps
        a, b = audioset.window_frames(10, "24000/1001")
        self.assertEqual(a, int(10 * 24000 / 1001))

    def test_a_bad_rate_is_none_rather_than_a_guess(self):
        self.assertIsNone(audioset.window_frames(0, "not-a-rate"))

    def test_the_window_is_two_seconds_because_shorter_measured_worse(self):
        """Measured on the same speech: 10/5/3/2 s all returned Speech at 0.77-0.78, 1 s returned
        0.60 and 0.5 s returned 0.21."""
        self.assertEqual(audioset.WINDOW_SECONDS, 2.0)
        self.assertEqual(audioset.HOP_SECONDS, 1.0)


class SpanTests(unittest.TestCase):
    def test_a_numpy_matrix_does_not_raise_on_truthiness(self):
        """`matrix or []` raises "The truth value of an array with more than one element is
        ambiguous" — live-caught on the first real matrix 2026-09-23."""
        self.assertEqual(audioset.spans_for("fighting", _matrix(), "24000/1001"), [])

    def test_none_is_empty_not_an_error(self):
        self.assertEqual(audioset.spans_for("fighting", None, "24000/1001"), [])

    def test_any_one_event_marks_the_window(self):
        """These are alternatives — a gunshot OR a scream OR breaking glass — not a conjunction."""
        M = _matrix()
        M[3, 427] = 0.74
        self.assertEqual(audioset.spans_for("fighting", M, "24/1"), [(72, 120)])

    def test_adjacent_windows_merge_into_one_span(self):
        M = _matrix()
        M[3, 427] = 0.74
        M[4, 14] = 0.31
        out = audioset.spans_for("fighting", M, "24/1")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], 72)

    def test_below_threshold_is_nothing(self):
        M = _matrix()
        M[3, 427] = audioset.THRESHOLD - 0.01
        self.assertEqual(audioset.spans_for("fighting", M, "24/1"), [])

    def test_a_concept_with_no_mapping_corroborates_nothing(self):
        M = _matrix()
        M[3, 427] = 0.99
        self.assertEqual(audioset.spans_for("sexual_act", M, "24/1"), [])

    def test_gore_ignores_gunfire(self):
        M = _matrix()
        M[3, 427] = 0.99
        self.assertEqual(audioset.spans_for("gore", M, "24/1"), [])
        M[3, 14] = 0.5
        self.assertTrue(audioset.spans_for("gore", M, "24/1"))


class ReasonTests(unittest.TestCase):
    def test_it_reports_which_event_fired_and_how_strongly(self):
        """The card has to say WHY. "corroborated by audio" is not a reason; "Gunshot 0.74" is, and
        it is what lets a wrong one be dismissed in a glance instead of by scrubbing the clip."""
        M = _matrix()
        M[3, 427] = 0.74
        M[5, 427] = 0.55
        M[6, 443] = 0.30
        heard = audioset.heard_in("fighting", M)
        self.assertAlmostEqual(heard["Gunshot"], 0.74, places=5)
        self.assertAlmostEqual(heard["Shatter"], 0.30, places=5)

    def test_it_reports_the_peak_not_the_last(self):
        M = _matrix()
        M[3, 427] = 0.74
        M[9, 427] = 0.21
        self.assertAlmostEqual(audioset.heard_in("fighting", M)["Gunshot"], 0.74, places=5)

    def test_it_is_ordered_loudest_first(self):
        M = _matrix()
        M[3, 443] = 0.30
        M[3, 427] = 0.90
        self.assertEqual(list(audioset.heard_in("fighting", M))[0], "Gunshot")

    def test_nothing_heard_is_an_empty_dict(self):
        self.assertEqual(audioset.heard_in("fighting", _matrix()), {})


if __name__ == "__main__":
    unittest.main()
