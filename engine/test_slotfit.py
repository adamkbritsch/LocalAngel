#!/usr/bin/python3
"""Tests for engine/slotfit.py — the version check and the word-by-word join.

Synthetic films built the way the real data was MEASURED to behave (2026-12-27): VidAngel's time
for a word is the local time minus one offset, floored to a 6-second slot."""
import random
import unittest

import lexicon
import slotfit

LEAF_OF = {"fuck": 61, "shit": 63, "ass": 53, "hell": 62, "bitch": 55, "god": 81}


def film(n=120, runtime=6000.0, seed=7, bases=("fuck", "shit", "ass", "hell", "bitch", "god")):
    """Local lexicon events: n words at random times."""
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        t = rnd.uniform(60.0, runtime - 60.0)
        b = rnd.choice(bases)
        out.append({"start": t, "end": t + 0.3, "base": b, "category": "profanity",
                    "severity": 3, "index": i, "text": b})
    out.sort(key=lambda e: e["start"])
    return out


def tag_for(event, offset, tag_id, scale=1.0):
    va = (event["start"] - offset) / scale
    slot = int(va // 6) * 6
    return {"tag_id": tag_id, "leaf_id": LEAF_OF[event["base"]], "mapped_to": "language",
            "start": slot, "end": slot}


def tags_for(events, offset_at, scale=1.0, keep=lambda i: True):
    return [tag_for(e, offset_at(e["start"]), i, scale) for i, e in enumerate(events) if keep(i)]


class FitTests(unittest.TestCase):
    def test_the_same_cut_fits_at_its_one_offset(self):
        ev = film()
        f = slotfit.fit(tags_for(ev, lambda t: 9.5), ev)
        self.assertEqual(f["verdict"], "fits")
        self.assertEqual(f["scale"], 1.0)
        # The offset is only known to within the slot's slack, never to the frame.
        self.assertAlmostEqual(f["offset"], 9.5, delta=1.0)
        self.assertGreaterEqual(f["matched"], 0.95 * f["typed"])
        self.assertTrue(slotfit.usable(f))
        self.assertFalse(slotfit.rejects(f))

    def test_a_negative_offset_and_words_the_asr_missed_still_fit(self):
        ev = film(seed=3)
        tags = tags_for(ev, lambda t: -1.0)
        heard = [e for i, e in enumerate(ev) if i % 4]          # a quarter never transcribed
        f = slotfit.fit(tags, heard)
        self.assertEqual(f["verdict"], "fits")
        self.assertAlmostEqual(f["offset"], -1.0, delta=1.0)

    def test_a_different_cut_is_rejected_and_says_where_it_parts(self):
        """Saw's shape: the director's cut gains footage as it goes, so the offset steps up."""
        ev = film(n=160, seed=11)
        f = slotfit.fit(tags_for(ev, lambda t: 2.0 if t < 1500 else (17.0 if t < 4500 else 30.0)), ev)
        self.assertEqual(f["verdict"], "different_cut")
        self.assertTrue(slotfit.rejects(f))
        self.assertFalse(slotfit.usable(f))
        self.assertIn("different cut", f["reasons"][0])
        self.assertTrue(any(s["own_offset"] for s in f["sections"]))

    def test_one_added_scene_in_the_middle_is_a_different_cut(self):
        ev = film(n=160, seed=5)
        f = slotfit.fit(tags_for(ev, lambda t: 0.0 if t < 3000 else 45.0), ev)
        self.assertEqual(f["verdict"], "different_cut")

    def test_a_timeline_for_another_film_matches_nothing(self):
        ev = film(seed=1)
        other = film(seed=2)
        f = slotfit.fit(tags_for(other, lambda t: 0.0), ev)
        self.assertEqual(f["verdict"], "no_match")
        self.assertTrue(slotfit.rejects(f))
        self.assertIn("do not line up", f["reasons"][0])

    def test_a_profanity_dense_film_is_not_rejected_by_chance_matches(self):
        """Pulp Fiction's shape: one word so common that a third of its tags find it at ANY
        offset. Chance must not read as a second offset, and a stretch the ASR could not hear
        (whisper looped for fourteen minutes there) must not read as a different cut."""
        ev = film(n=900, runtime=9000.0, seed=9, bases=("fuck", "fuck", "fuck", "shit", "ass"))
        tags = tags_for(ev, lambda t: -1.0)
        heard = [e for e in ev if not (5000 < e["start"] < 5900 and e["index"] % 3)]
        f = slotfit.fit(tags, heard)
        self.assertEqual(f["verdict"], "fits", f["reasons"])
        self.assertAlmostEqual(f["offset"], -1.0, delta=1.0)
        self.assertGreater(f["chance"], 0)

    def test_a_pal_speedup_master_is_found_at_its_scale(self):
        ev = film(n=140, seed=4)
        f = slotfit.fit(tags_for(ev, lambda t: 3.0, scale=24.0 / 25.0), ev)
        self.assertEqual(f["verdict"], "fits")
        self.assertAlmostEqual(f["scale"], 24.0 / 25.0, places=4)

    def test_too_few_word_tags_is_unverified_not_a_rejection(self):
        ev = film(n=3, seed=6)
        f = slotfit.fit(tags_for(ev, lambda t: 4.0), ev)
        self.assertEqual(f["verdict"], "unverified")
        self.assertFalse(slotfit.rejects(f))
        self.assertFalse(slotfit.usable(f))
        self.assertIn("too few", f["reasons"][0])

    def test_a_handful_of_tags_that_all_land_is_enough(self):
        ev = film(n=6, seed=8)
        f = slotfit.fit(tags_for(ev, lambda t: 4.0), ev)
        self.assertEqual(f["verdict"], "fits")

    def test_garbage_is_total(self):
        for tags, ev in ((None, None), ([], []), (["x", {"mapped_to": "language", "start": "a"}], [{}]),
                         ([{"mapped_to": "language", "start": 5, "end": 5}], None)):
            try:
                f = slotfit.fit(tags, [e for e in (ev or []) if isinstance(e, dict) and "start" in e])
            except Exception as exc:  # noqa: BLE001
                self.fail("fit raised %r" % exc)
            self.assertEqual(f["verdict"], "unverified")
            self.assertEqual(f["offset"], 0.0)

    def test_only_language_tags_take_part(self):
        ev = film()
        tags = tags_for(ev, lambda t: 9.5)
        tags += [{"tag_id": 9000 + i, "leaf_id": 15, "mapped_to": "violence",
                  "start": 600 * i, "end": 600 * i + 12} for i in range(8)]
        self.assertEqual(slotfit.fit(tags, ev)["typed"], len(ev))


class AssignTests(unittest.TestCase):
    def test_every_tag_gets_its_own_word(self):
        ev = film()
        tags = tags_for(ev, lambda t: 9.5)
        f = slotfit.fit(tags, ev)
        rows = slotfit.assign(tags, ev, f)
        self.assertEqual(len(rows), len(tags))
        pinned = [r for r in rows if r["events"]]
        self.assertGreaterEqual(len(pinned), 0.95 * len(rows))
        used = [id(r["events"][0]) for r in pinned]
        self.assertEqual(len(used), len(set(used)), "a heard word was given to two tags")
        for r in pinned:
            self.assertIn(r["events"][0]["base"], r["kinds"])
            self.assertTrue(r["window"][0] <= r["events"][0]["start"] <= r["window"][1])

    def test_two_words_in_one_slot_go_to_two_tags(self):
        ev = [{"start": 97.0, "end": 97.3, "base": "shit", "category": "crude", "severity": 3,
               "index": 0, "text": "shit"},
              {"start": 100.5, "end": 100.8, "base": "shit", "category": "crude", "severity": 3,
               "index": 1, "text": "shit"}]
        tags = [{"tag_id": 1, "leaf_id": 63, "mapped_to": "language", "start": 96, "end": 96},
                {"tag_id": 2, "leaf_id": 63, "mapped_to": "language", "start": 96, "end": 96}]
        rows = slotfit.assign(tags, ev, {"verdict": "fits", "scale": 1.0, "offset": 0.0})
        self.assertEqual(sorted(r["events"][0]["index"] for r in rows), [0, 1])

    def test_a_tag_takes_only_a_word_of_its_own_kind(self):
        ev = [{"start": 100.0, "end": 100.3, "base": "hell", "category": "profanity", "severity": 1,
               "index": 0, "text": "hell"}]
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 96}]
        rows = slotfit.assign(tags, ev, {"verdict": "fits", "scale": 1.0, "offset": 0.0})
        self.assertEqual(rows[0]["events"], [])
        self.assertEqual(rows[0]["window"], (95.5, 102.5))

    def test_an_unknown_leaf_takes_any_listed_word_but_only_after_the_named_tags(self):
        ev = [{"start": 100.0, "end": 100.3, "base": "shit", "category": "crude", "severity": 3,
               "index": 0, "text": "shit"}]
        tags = [{"tag_id": 1, "leaf_id": 999, "mapped_to": "language", "start": 96, "end": 96},
                {"tag_id": 2, "leaf_id": 63, "mapped_to": "language", "start": 96, "end": 96}]
        rows = {r["tag_id"]: r for r in slotfit.assign(tags, ev, {"scale": 1.0, "offset": 0.0})}
        self.assertEqual(len(rows[2]["events"]), 1)
        self.assertEqual(rows[1]["events"], [])

    def test_two_leaves_may_share_one_word_but_two_tags_of_one_leaf_may_not(self):
        """VidAngel tags one "goddamn" as profanity (60) AND as blasphemy (81)."""
        ev = [{"start": 100.0, "end": 100.4, "base": "goddamn", "category": "deity", "severity": 3,
               "index": 0, "text": "goddamn"}]
        tags = [{"tag_id": 1, "leaf_id": 60, "mapped_to": "language", "start": 96, "end": 96},
                {"tag_id": 2, "leaf_id": 81, "mapped_to": "language", "start": 96, "end": 96},
                {"tag_id": 3, "leaf_id": 81, "mapped_to": "language", "start": 96, "end": 96}]
        rows = {r["tag_id"]: r for r in slotfit.assign(tags, ev, {"scale": 1.0, "offset": 0.0})}
        self.assertEqual(len(rows[1]["events"]), 1)
        self.assertEqual(len(rows[2]["events"]) + len(rows[3]["events"]), 1)

    def test_a_long_tag_takes_every_word_of_its_kind_inside_it(self):
        ev = [{"start": 100.0 + 5 * i, "end": 100.3 + 5 * i, "base": "fuck", "category": "profanity",
               "severity": 4, "index": i, "text": "fuck"} for i in range(5)]
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 120}]
        rows = slotfit.assign(tags, ev, {"scale": 1.0, "offset": 0.0})
        self.assertEqual(len(rows[0]["events"]), 5)

    def test_word_events_come_from_the_lexicon_at_any_tier(self):
        lx = lexicon.Lexicon()
        words = [{"text": "Hell,", "start_cs": 1000, "end_cs": 1030},
                 {"text": "table", "start_cs": 1100, "end_cs": 1130},
                 {"text": "fucking", "start_cs": 1200, "end_cs": 1250}, "junk", {"text": "shit"}]
        ev = slotfit.word_events(words, lx)
        self.assertEqual([(e["base"], e["start"]) for e in ev], [("hell", 10.0), ("fuck", 12.0)])

    def test_a_slot_window_runs_to_the_end_of_the_last_slot(self):
        f = {"scale": 1.0, "offset": 10.0}
        self.assertEqual(slotfit.slot_window(f, 600, 612, pad=0.0), (610.0, 628.0))


if __name__ == "__main__":
    unittest.main()
