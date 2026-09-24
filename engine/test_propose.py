"""Proposing frames to label for violence, from the audio track.

The guarantee every test here guards is that this is a LABELLING AID and not a detector: it selects
what a person looks at, it says so, and nothing it produces can reach a film. mine.py's red prior
earned that constraint by returning 0 gore in its 36 best frames — a proposer is allowed to be wrong
most of the time, and is not allowed to be believed."""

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
