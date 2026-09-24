"""Proposing frames to label for violence, from the audio track.

The guarantee every test here guards is that this is a LABELLING AID and not a detector: it selects
what a person looks at, it says so, and nothing it produces can reach a film. mine.py's red prior
earned that constraint by returning 0 gore in its 36 best frames — a proposer is allowed to be wrong
most of the time, and is not allowed to be believed."""

import json
import os
import shutil
import tempfile
import unittest

import audioset
import propose


def row(**kw):
    """One CED output row: 527 probabilities, not logits (the tensor's name lies)."""
    r = [0.0] * 527
    for k, v in kw.items():
        r[int(k)] = v
    return r


GUNSHOT, SCREAM, SPEECH = "427", "14", "0"


class ProposalSetTests(unittest.TestCase):
    def test_gore_is_proposed_by_gunfire_and_impacts_not_only_by_screams(self):
        """audioset.CORROBORATES["gore"] accepts distress sounds ONLY, because a gunshot does not mean
        there is blood on screen — that is the right rule for a second vote on a moment going in front
        of Adam. It is the wrong rule for choosing what to look at: most gore follows gunfire or an
        impact with nobody screaming, so proposing from distress alone discards most candidates before
        anybody sees them."""
        self.assertIn(427, propose.PROPOSES["gore"])          # Gunshot
        self.assertNotIn(427, audioset.CORROBORATES["gore"])
        self.assertIn(14, propose.PROPOSES["gore"])           # Screaming

    def test_fireworks_are_still_excluded(self):
        """Deliberately excluded from audioset's groups: a celebration scene is exactly the false
        positive that would make this feel broken, and widening the proposal table must not sneak it
        back in through a different door."""
        for ids in propose.PROPOSES.values():
            self.assertNotIn(432, ids)


class LoudWindowTests(unittest.TestCase):
    def test_a_window_carries_only_its_strongest_event(self):
        """The sheet caption has room for one reason, and "Gunshot 0.74" is a reason a person can act
        on in one glance."""
        m = [row(**{GUNSHOT: 0.8, SCREAM: 0.4})]
        self.assertEqual(propose.loud_windows(m, propose.PROPOSES["gore"]),
                         [(0, "Gunshot", 0.8)])

    def test_quiet_windows_propose_nothing(self):
        m = [row(**{SPEECH: 0.9}), row()]
        self.assertEqual(propose.loud_windows(m, propose.PROPOSES["gore"]), [])

    def test_the_matrix_is_read_as_probabilities_not_logits(self):
        """Measured 2026-09-23: CED's output tensor is named `logits` and is already sigmoided.
        Applying another activation turns a gunshot probability of 0.00003 into 0.5000, which is above
        threshold — so every second of a sitcom would propose gore."""
        m = [row(**{GUNSHOT: 0.00003})]
        self.assertEqual(propose.loud_windows(m, propose.PROPOSES["gore"]), [])


class WindowShapeTests(unittest.TestCase):
    def test_the_gore_window_trails_the_sound_further_than_it_leads_it(self):
        """The one piece of modelling here: the shot fires, and the wound is on screen for the seconds
        AFTER. A symmetric window spends half its candidates on the frames before anything happened."""
        lead, trail = propose.WINDOW_SECONDS["gore"]
        self.assertGreater(trail, lead)
        self.assertEqual(propose.WINDOW_SECONDS["fighting"][0],
                         propose.WINDOW_SECONDS["fighting"][1])

    def test_the_span_is_converted_through_the_rational_rate(self):
        """The audio window and the video span have to agree about where they are. Converting twice in
        two places is how the two halves of a fusion end up a second apart."""
        span = propose.candidate_span(10, "24000/1001", 0.0, 0.0)
        audio = audioset.window_frames(10, "24000/1001")
        self.assertEqual(span, audio)

    def test_an_unusable_rate_proposes_nothing_rather_than_guessing_24(self):
        self.assertIsNone(propose.candidate_span(0, None, 1.0, 1.0))

    def test_only_frames_that_exist_on_disk_are_proposed(self):
        """A span with no sampled frame in it proposes nothing rather than its nearest neighbour, which
        would put a frame on a sheet that the event was not about."""
        sampled = [0, 12, 24, 36, 48]
        self.assertEqual(propose.frames_inside(sampled, (13, 30)), [24])
        self.assertEqual(propose.frames_inside(sampled, (100, 200)), [])


class ProposeTests(unittest.TestCase):
    SAMPLED = list(range(0, 24000, 12))

    def test_the_box_is_the_WHOLE_FRAME_because_audio_localises_nothing(self):
        """A tighter box would be a claim nobody can support. The full-frame box is also what makes
        the sheet show the whole picture, which is what a frame-level label needs."""
        rows = propose.propose("gore", [row(**{GUNSHOT: 0.7})], self.SAMPLED, "24000/1001")
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(r["box"], [0.0, 0.0, 1.0, 1.0])

    def test_candidates_are_spread_across_the_film(self):
        """The loudest forty windows of an action film are routinely forty consecutive seconds of one
        sequence, which is one judgement repeated forty times and a wasted sheet."""
        m = [row(**{GUNSHOT: 0.9}) for _ in range(200)]
        rows = propose.propose("gore", m, self.SAMPLED, "24000/1001", limit=10)
        frames = [r["frame"] for r in rows]
        self.assertEqual(len(frames), 10)
        for a, b in zip(frames, frames[1:]):
            self.assertGreaterEqual(b - a, propose.mine.MIN_GAP_FRAMES)

    def test_a_frame_is_proposed_once_however_many_events_reach_it(self):
        """Overlapping windows at a 1-second hop mean the same frame is inside several spans. Judging
        it twice is two identical cells on one sheet."""
        m = [row(**{GUNSHOT: 0.9}) for _ in range(5)]
        rows = propose.propose("gore", m, self.SAMPLED, "24000/1001", limit=48, min_gap=1)
        self.assertEqual(len(rows), len({r["frame"] for r in rows}))

    def test_a_silent_film_proposes_nothing_rather_than_the_reddest_frames(self):
        """Returning something regardless is how the red prior wasted a sheet. No audio evidence means
        no proposal, and the caller is told the count."""
        self.assertEqual(propose.propose("gore", [row() for _ in range(20)], self.SAMPLED,
                                        "24000/1001"), [])

    def test_an_unknown_concept_proposes_nothing(self):
        self.assertEqual(propose.propose("nudity", [row(**{GUNSHOT: 0.9})], self.SAMPLED,
                                        "24000/1001"), [])

    def test_the_document_says_out_loud_that_it_is_not_evidence(self):
        """This file sits in a scan directory next to detections.json and has the same shape. The one
        thing that stops it being read as findings later is the sentence inside it."""
        doc = propose.proposals_document("gore", [{"frame": 12}], "pos_film")
        self.assertEqual(doc["proposed_by"], "audio")
        self.assertIn("LABELLING only", doc["note"])
        self.assertIn("not evidence", doc["note"])
        self.assertEqual(len(doc["detections"]), 1)


if __name__ == "__main__":
    unittest.main()


class LabellingLoopTests(unittest.TestCase):
    """The whole loop on a synthetic scan: propose -> sheet -> judge -> truth -> training rows.

    WHY THIS IS THE TEST THAT MATTERS. Every piece of the violence path existed before this branch and
    the concept probe still had no way to be trained, because nothing joined them up: nothing proposed a
    frame to look at, and nothing turned a judged frame into truth. Unit tests on each piece would have
    passed the whole time. So this drives the joins, with a real contact sheet rendered by the real
    sheet builder, and ends where train_probe starts — at concepts.training_rows.

    What it cannot show is whether any of those frames actually contain gore. That is the one input a
    person has to supply, and the reason this is a design rather than a detector."""

    STRIDE = 12
    RATE = "24000/1001"
    N = 200                       # 200 sampled frames: 100 seconds of film at 2 fps

    @classmethod
    def setUpClass(cls):
        cls.made, cls.why = True, ""
        try:
            import numpy as np
            from PIL import Image
            cls.tmp = tempfile.mkdtemp()
            cls.set_dir = os.path.join(cls.tmp, "pos_testfilm")
            fdir = os.path.join(cls.set_dir, "frames")
            os.makedirs(fdir)
            for k in range(cls.N):
                Image.new("RGB", (320, 180), (20 + k % 60, 30, 40)).save(
                    os.path.join(fdir, "%d.jpg" % (k * cls.STRIDE)))
            # A CED matrix at a 1-second hop: gunfire at windows 10 and 40, a scream at 70, and a
            # window of pure Speech that must propose nothing at all.
            events = np.zeros((100, 527), dtype=np.float32)
            events[10, 427] = 0.81
            events[40, 427] = 0.64
            events[70, 14] = 0.55
            events[5, 0] = 0.95
            np.savez(os.path.join(cls.set_dir, "audio_events.npz"), events=events)
        except Exception as e:
            cls.made, cls.why = False, "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmp", None):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if not self.made:
            self.fail("could not build the scan fixture: %s" % self.why)

    def _proposals(self, limit=12):
        rc = propose.main([self.set_dir, "--concept", "gore", "--rate", self.RATE,
                           "--stride", str(self.STRIDE), "--limit", str(limit)])
        self.assertEqual(rc, 0)
        path = os.path.join(self.set_dir, "proposals.json")
        self.assertFalse(os.path.exists(path + ".part"), "an atomic write left its .part behind")
        with open(path) as fh:
            return json.load(fh)

    def test_the_candidates_land_inside_the_windows_the_audio_named(self):
        """Window 10 at a 1-second hop is 10 s in, which at 24000/1001 is frame 240; the gore window
        leads by 1 s and trails by 4, so the candidates belong to frames 216-360 and nowhere else."""
        doc = self._proposals()
        frames = sorted(d["frame"] for d in doc["detections"])
        self.assertTrue(frames)
        for f in frames:
            self.assertTrue(216 <= f <= 360 or 936 <= f <= 1080 or 1656 <= f <= 1800,
                            "frame %d is not inside any audio window" % f)

    def test_a_window_of_speech_proposes_nothing(self):
        """Window 5 is Speech at 0.95 — louder than every violent event in the fixture. A proposer
        that ranked by loudness rather than by class would put a dialogue scene on the sheet."""
        frames = [d["frame"] for d in self._proposals()["detections"]]
        for f in frames:
            self.assertFalse(96 <= f <= 168, "a Speech window proposed frame %d" % f)

    def test_the_sheet_builder_renders_the_proposals(self):
        """The reason proposals are detection-shaped with a full-frame box: one sheet builder, one
        judged store, one identity scheme, whether the candidate came from a detector or from a sound."""
        import verify
        self._proposals()
        out = os.path.join(self.tmp, "sheet.jpg")
        sheet = verify.build_sheet(self.set_dir, "pos_testfilm", "gore", out, per_label=12,
                                   source="proposals.json")
        self.assertEqual(sheet["path"], out)
        self.assertEqual(len(sheet["cells"]), 12)
        self.assertTrue(os.path.getsize(out) > 1000)
        self.assertEqual(sheet["cells"][0]["frame"], min(c["frame"] for c in sheet["cells"]))

    def test_the_loop_closes_where_train_probe_starts(self):
        """End to end: proposed, rendered, judged, stored, converted, and read back by the function the
        trainer calls. Two frames judged real become two positive rows."""
        import concepts
        import truth
        import verify
        self._proposals()
        sheet = verify.build_sheet(self.set_dir, "pos_testfilm", "gore",
                                   os.path.join(self.tmp, "s2.jpg"), per_label=12,
                                   source="proposals.json")
        verdicts = {c["index"]: (i < 2) for i, c in enumerate(sheet["cells"])}
        store, recorded, unknown = verify.record({}, "pos_testfilm", "gore", sheet["cells"], verdicts)
        self.assertEqual((recorded, unknown), (12, []))
        path = verify.save_labels(os.path.join(self.tmp, "labels.json"), store)
        back = verify.load_labels(path)

        regions, examined = truth.from_judged_frames(back, "gore", "pos_testfilm", self.STRIDE)
        t = truth.new_truth("fpTEST", "testfilm.mkv", self.RATE, self.N * self.STRIDE)
        t["regions"] = regions
        for a, b in examined:
            truth.add_examined(t, a, b)
        frames = [k * self.STRIDE for k in range(self.N)]
        idx, y = concepts.training_rows(t, frames, "gore")
        self.assertEqual(int(sum(y)), 2)
        self.assertEqual(len(idx), 12)

    def test_the_188_frames_nobody_looked_at_are_not_negatives(self):
        """The guarantee the whole truth format exists for. 200 frames were extracted and 12 judged; a
        trainer that treated the other 188 as "fine" would learn that whatever is in them is
        acceptable, and the number would look better for it."""
        import concepts
        import truth
        import verify
        self._proposals()
        sheet = verify.build_sheet(self.set_dir, "pos_testfilm", "gore",
                                   os.path.join(self.tmp, "s3.jpg"), per_label=12,
                                   source="proposals.json")
        store, _r, _u = verify.record({}, "pos_testfilm", "gore", sheet["cells"],
                                      {c["index"]: False for c in sheet["cells"]})
        regions, examined = truth.from_judged_frames(store, "gore", "pos_testfilm", self.STRIDE)
        t = truth.new_truth("fpTEST", "testfilm.mkv", self.RATE, self.N * self.STRIDE)
        t["regions"] = regions
        for a, b in examined:
            truth.add_examined(t, a, b)
        frames = [k * self.STRIDE for k in range(self.N)]
        idx, y = concepts.training_rows(t, frames, "gore")
        self.assertEqual(len(idx), 12)
        self.assertEqual(int(sum(y)), 0)
        self.assertLess(len(idx), self.N)
