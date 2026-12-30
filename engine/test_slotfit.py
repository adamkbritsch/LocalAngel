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

    def test_one_row_of_swearing_on_another_is_no_fit(self):
        """Swearing comes in rows, so the row of one film meets the row of another at some offset: more
        words than luck allows, and still hardly any of the list (8 of 1,800 wrong pairs, 2026-12-29)."""
        words = lambda ts: [{"start": t, "end": t + 0.3, "base": "fuck", "index": i, "text": "fuck"}
                            for i, t in enumerate(ts)]
        row = [2000.0 + 23 * i for i in range(14)]
        heard = words(row)
        other = words([60.0 + 41.3 * i for i in range(25)] + [t + 100 for t in row]
                      + [3500.0 + 53.7 * i for i in range(25)])
        f = slotfit.fit(tags_for(other, lambda t: 0.0), heard)
        self.assertLess(f["matched"], f["typed"] / 3.0)
        self.assertEqual(f["verdict"], "no_match")
        self.assertIn("%d of %d" % (f["matched"], f["typed"]), f["reasons"][0])

    def test_all_of_a_few_marks_in_place_is_not_the_wrong_version(self):
        """Five of five was "do not line up at any offset": too few to rule luck out is all it shows."""
        ev = film(n=200, seed=8, bases=("fuck", "shit"))
        f = slotfit.fit(tags_for(ev, lambda t: 4.0, keep=lambda i: i % 40 == 0), ev)
        self.assertEqual((f["matched"], f["typed"]), (5, 5))
        self.assertEqual(f["verdict"], "unverified")
        self.assertFalse(slotfit.usable(f))
        self.assertIn("5 of the 5", f["reasons"][0])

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

    def test_a_word_that_is_only_written_in_the_picture_is_no_spoken_one(self):
        """It took a word of its kind from the tag that means it, was listened for again and silenced its slot
        (2026-12-29). One that is written AND said stays a spoken word."""
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 60, "end": 60, "description": "f*ck"},
                {"tag_id": 2, "leaf_id": 74, "mapped_to": "language", "start": 66, "end": 66, "seen": True},
                {"tag_id": 3, "leaf_id": 74, "mapped_to": "language", "start": 72, "end": 72, "seen": True, "said": True}]
        self.assertEqual([t["tag_id"] for t in slotfit.word_tags(tags)], [1, 3])

    def mild(self, offset, seed=4, said=("stupid", "geez", "butt", "stupid's")):
        """A family film: 24 marks of words no list of ours has, spelled by their descriptions, and its words."""
        rnd = random.Random(seed)
        words, tags = [], []
        for i in range(24):
            t, w = 60.0 + 230.0 * i + rnd.uniform(0, 90), said[i % len(said)]
            words += [{"text": x, "start_cs": (t + k) * 100, "end_cs": (t + k) * 100 + 30}
                      for k, x in enumerate(("you", w + ",", "come", "here"))]
            slot = int((t + 1 - offset) // 6) * 6
            tags.append({"tag_id": i, "leaf_id": 999, "mapped_to": "language", "root": "Profanity",
                         "description": (w[:2] + "*" + w[3:]).replace("'s", ""), "start": slot, "end": slot})
        return words, tags

    def test_a_film_whose_marked_words_are_on_no_list_is_checked_by_them(self):
        """It was refused as the wrong version: a word no list has could only be found as a listed one."""
        words, tags = self.mild(8.0)
        events = slotfit.word_events(words, lexicon.Lexicon())
        self.assertEqual(events, [])
        f = slotfit.fit(tags, events, words)
        self.assertEqual((f["verdict"], f["scale"], f["matched"]), ("fits", 1.0, 24))
        self.assertAlmostEqual(f["offset"], 8.0, delta=1.0)
        self.assertGreaterEqual(f["exact"], 20)
        other = self.mild(8.0, seed=9)[0]
        self.assertFalse(slotfit.usable(slotfit.fit(tags, slotfit.word_events(other, lexicon.Lexicon()), other)))

    def test_marks_that_name_no_word_prove_no_wrong_version(self):
        """Nine sentences about what is said and one word: nothing of them can be looked for."""
        ev = film()
        tags = [dict(t, leaf_id=999, description="Somebody talks about a lady.") for t in tags_for(film(n=9, seed=8), lambda t: 0.0)]
        f = slotfit.fit(tags + tags_for(ev[:1], lambda t: 0.0), ev, [])
        self.assertEqual((f["verdict"], f["typed"]), ("unverified", 1))
        self.assertIn("only 1 spoken word ", f["reasons"][0])
        self.assertFalse(slotfit.rejects(f))
        f = slotfit.fit([dict(t, description="") for t in tags], ev, [])        # not even a sentence
        self.assertEqual((f["verdict"], f["typed"]), ("unverified", 9))
        self.assertIn("only 0 words of this title are marked by name", f["reasons"][0])

    def test_too_few_word_tags_is_unverified_not_a_rejection(self):
        ev = film(n=3, seed=6)
        f = slotfit.fit(tags_for(ev, lambda t: 4.0), ev)
        self.assertEqual(f["verdict"], "unverified")
        self.assertFalse(slotfit.rejects(f))
        self.assertFalse(slotfit.usable(f))
        self.assertIn("too few", f["reasons"][0])

    def few(self, heard, marked, offset=lambda t: 4.0):
        """slotfit.few of a film with these words heard, and of a list with these marked: [(seconds, word)]."""
        row = lambda i, w: {"start": float(w[0]), "end": w[0] + 0.3, "base": w[1], "index": i, "text": w[1]}
        ev = [row(i, w) for i, w in enumerate(heard)]
        return slotfit.few(tags_for([row(i, w) for i, w in enumerate(marked)], offset), ev)

    def test_two_to_four_marks_all_in_place_at_one_offset(self):
        for words in ([(600, "hell"), (3000, "hell")], [(600, "hell"), (1500, "ass"), (4000, "shit"), (4500, "hell")]):
            got = self.few(words, words)
            self.assertEqual((got["placed"], got["marks"]), (len(words), len(words)))
            self.assertTrue(got["offset_lo"] < 4.0 < got["offset_hi"], got)
            self.assertLess(got["offset_hi"] - got["offset_lo"], slotfit.SLOT_S + 3)

    def test_and_every_offset_they_allow_is_in_its_span(self):
        """The black screens cover the whole of it (slot_window)."""
        for off in (0.0, 1.3, 2.9, 4.4, 5.9):
            got = self.few([(603, "hell"), (3603, "ass")], [(603, "hell"), (3603, "ass")], lambda t: off)
            self.assertTrue(got["offset_lo"] <= off - 0.5 and off + 0.5 <= got["offset_hi"], (off, got))

    def test_one_mark_or_none_says_nothing(self):
        self.assertIsNone(self.few([(600, "hell")], [(600, "hell")]))
        self.assertIsNone(self.few([(600, "hell")], []))
        self.assertIsNone(slotfit.few(None, None))

    def test_nor_do_two_offsets_that_would_both_do(self):
        twice = [(600, "hell"), (640, "hell"), (3000, "ass"), (3040, "ass")]
        self.assertIsNone(self.few(twice, twice[::2]))

    def test_nor_a_stretch_so_long_that_the_offset_is_anybodys_guess(self):
        """The same word again and again: every scene would be black for half a minute more."""
        row = [(600 + 5 * i, "hell") for i in range(8)]
        self.assertIsNone(self.few(row + [(3000 + 5 * i, "ass") for i in range(8)], [(615, "hell"), (3015, "ass")]))

    def test_nor_words_said_so_often_that_luck_would_place_them(self):
        """Two marks in a film that says both words every minute or so prove nothing; four do."""
        often = lambda t, w: [(t + d, w) for d in (-290, -215, -130, 0, 95, 180, 260)]
        heard = often(600, "hell") + [(t + 7, w) for t, w in often(3000, "ass")[:3]] + often(3000, "ass")[3:]
        self.assertIsNone(self.few(heard, [(600, "hell"), (3000, "ass")]))
        more = [(4000, "shit"), (5000, "bitch")]
        self.assertEqual(self.few(heard + more, [(600, "hell"), (3000, "ass")] + more)["placed"], 4)

    def test_nor_an_offset_no_cut_of_the_same_film_has(self):
        self.assertIsNone(self.few([(700, "hell"), (3100, "ass")], [(600, "hell"), (3000, "ass")]))

    def test_one_of_two_or_three_that_is_not_there_is_too_many(self):
        words = [(600, "hell"), (1500, "ass"), (4000, "shit")]
        self.assertIsNone(self.few(words[:1], words[:2]))
        self.assertIsNone(self.few(words[:2], words))

    def test_one_of_four_may_be_unheard(self):
        words = [(600, "hell"), (1500, "ass"), (4000, "shit"), (4500, "hell")]
        for gone in range(4):
            got = self.few(words[:gone] + words[gone + 1:], words)
            self.assertEqual((got["placed"], got["marks"]), (3, 4))

    def test_but_not_one_that_is_heard_at_another_offset_behind_the_rest(self):
        """That is what a scene added or taken out looks like. Between two that are in place it is not."""
        words = [(600, "hell"), (1500, "ass"), (4000, "shit"), (4500, "hell")]
        self.assertIsNone(self.few(words[:3] + [(4530, "hell")], words))
        self.assertIsNone(self.few([(570, "hell")] + words[1:], words))
        self.assertEqual(self.few(words[:2] + [(4030, "shit"), words[3]], words)["placed"], 3)

    def test_a_word_only_read_has_its_lines_time_and_places_nothing(self):
        words = [(600, "hell"), (3000, "ass")]
        ev = [{"start": float(t), "end": t + 0.3, "base": w, "index": i, "text": w} for i, (t, w) in enumerate(words)]
        tags = tags_for(ev, lambda t: 4.0)
        self.assertIsNotNone(slotfit.few(tags, ev))
        self.assertIsNone(slotfit.few(tags, [dict(ev[0], heard=False), ev[1]]))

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

    def _fuck(self, start, index, end=None):
        return {"start": start, "end": end if end is not None else start + 0.4, "base": "fuck",
                "category": "profanity", "severity": 4, "index": index, "text": "fucking"}

    def test_a_tag_with_no_word_takes_a_free_one_that_starts_just_outside_its_slot(self):
        """Live-caught 2026-12-28 on Pulp Fiction (22:04, 58:58): the word began 0.13 s and
        0.28 s before the window, no tag held it, and the tag silenced its whole slot, 7.5 s,
        beside a word that was muted on its own anyway. VidAngel tags every such word, so a
        free word of the kind beside a tag with none are each other's."""
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 96}]
        f = {"scale": 1.0, "offset": 0.0}
        self.assertEqual(slotfit.assign(tags, [], f)[0]["window"], (95.5, 102.5))
        for start in (95.37, 95.22, 94.1, 102.9, 103.9):
            rows = slotfit.assign(tags, [self._fuck(start, 0)], f)
            self.assertEqual(len(rows[0]["events"]), 1, start)
            self.assertIs(rows[0].get("edge"), True)
        for start in (93.9, 104.1, 80.0):                   # further than EDGE_S: not its word
            self.assertEqual(slotfit.assign(tags, [self._fuck(start, 0)], f)[0]["events"], [], start)
        self.assertEqual(slotfit.EDGE_S, 1.5)

    def test_a_word_inside_the_slot_is_always_taken_first(self):
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 96}]
        rows = slotfit.assign(tags, [self._fuck(95.3, 0), self._fuck(99.0, 1)],
                              {"scale": 1.0, "offset": 0.0})
        self.assertEqual([e["index"] for e in rows[0]["events"]], [1])
        self.assertNotIn("edge", rows[0])

    def test_the_nearest_free_word_is_the_one_taken(self):
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 96}]
        rows = slotfit.assign(tags, [self._fuck(94.2, 0), self._fuck(102.8, 1)],
                              {"scale": 1.0, "offset": 0.0})
        self.assertEqual([e["index"] for e in rows[0]["events"]], [1])

    def test_a_word_another_tag_holds_is_never_taken_from_outside(self):
        # The neighbour's word is the neighbour's. Two tags and one word is the case that
        # stays a whole-slot mute: nothing here says the second tag is a duplicate.
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 90, "end": 90},
                {"tag_id": 2, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 96}]
        rows = {r["tag_id"]: r for r in slotfit.assign(
            tags, [self._fuck(95.2, 0)], {"scale": 1.0, "offset": 0.0})}
        self.assertEqual(len(rows[1]["events"]), 1)
        self.assertEqual(rows[2]["events"], [])
        # Nor one a tag of ANOTHER leaf holds: it is that tag's word.
        tags = [{"tag_id": 1, "leaf_id": 60, "mapped_to": "language", "start": 90, "end": 90},
                {"tag_id": 2, "leaf_id": 81, "mapped_to": "language", "start": 96, "end": 96}]
        ev = [{"start": 95.2, "end": 95.6, "base": "goddamn", "category": "deity", "severity": 3,
               "index": 0, "text": "goddamn"}]
        rows = {r["tag_id"]: r for r in slotfit.assign(tags, ev, {"scale": 1.0, "offset": 0.0})}
        self.assertEqual((len(rows[1]["events"]), rows[2]["events"]), (1, []))

    def test_the_same_word_heard_and_read_is_one_word(self):
        """MEASURED the same day (2:10:19): one "goddamn" was in the list twice, heard as
        "damn" and read as "goddamn" 0.03 s apart. A tag held the read one; the heard one
        looked free and would have told the tag of the slot before that its word was found."""
        tags = [{"tag_id": 1, "leaf_id": 60, "mapped_to": "language", "start": 90, "end": 90},
                {"tag_id": 2, "leaf_id": 60, "mapped_to": "language", "start": 96, "end": 96}]
        ev = [{"start": 103.20, "end": 103.6, "base": "goddamn", "category": "deity", "severity": 3,
               "index": 0, "text": "goddamn", "heard": False},
              {"start": 103.23, "end": 103.5, "base": "damn", "category": "profanity", "severity": 1,
               "index": 1, "text": "damn", "heard": True}]
        tags[0]["start"] = tags[0]["end"] = 102
        tags[1]["start"] = tags[1]["end"] = 96
        rows = {r["tag_id"]: r for r in slotfit.assign(tags, ev, {"scale": 1.0, "offset": 0.0})}
        self.assertEqual(len(rows[1]["events"]), 1)
        self.assertEqual(rows[2]["events"], [])

    def test_a_tag_that_names_no_word_takes_nothing_from_outside(self):
        tags = [{"tag_id": 1, "leaf_id": 999, "mapped_to": "language", "start": 96, "end": 96}]
        rows = slotfit.assign(tags, [self._fuck(95.3, 0)], {"scale": 1.0, "offset": 0.0})
        self.assertEqual(rows[0]["events"], [])

    def test_a_long_tag_takes_nothing_from_outside(self):
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 96, "end": 120}]
        rows = slotfit.assign(tags, [self._fuck(95.3, 0)], {"scale": 1.0, "offset": 0.0})
        self.assertEqual(rows[0]["events"], [])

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


    def test_a_slot_is_longer_in_a_film_that_runs_slower(self):
        f = {"scale": 25.0 / 24.0, "offset": 0.0}
        self.assertEqual(slotfit.slot_window(f, 600, 600, pad=0.0), (625.0, 631.25))


class OffsetTests(unittest.TestCase):
    """HOW WELL THE OFFSET IS KNOWN (live-caught 2026-12-27 on Drive: this Mac fitted +9.25 s and
    the Ally +10.375 s for the same file, so every black screen sat 27 frames apart on the two)."""

    def test_the_peak_is_the_widest_plateau_not_the_first_bin_to_reach_the_top(self):
        """Drive's own counts that day, one bin every quarter second from +9.0 s: a lone bin
        reached 47 a step before the real plateau did, and it was taken."""
        counts = [45, 47, 46, 47, 47, 47, 47, 45, 45, 43]
        first = int(round((9.0 + slotfit.OFFSET_RANGE) / slotfit.OFFSET_STEP))
        hist = [0] * slotfit._nbins()
        hist[first:first + len(counts)] = counts
        best, offset = slotfit._peak(hist)
        self.assertEqual(best, 47)
        self.assertAlmostEqual(offset, 10.125)

    def test_two_plateaus_of_one_width_keep_the_first(self):
        hist = [0] * slotfit._nbins()
        a = int(round((5.0 + slotfit.OFFSET_RANGE) / slotfit.OFFSET_STEP))
        hist[a:a + 2] = [9, 9]
        hist[a + 10:a + 12] = [9, 9]
        self.assertAlmostEqual(slotfit._peak(hist)[1], 5.125)

    def test_a_fit_says_how_far_the_offset_could_be_out(self):
        ev = film()
        f = slotfit.fit(tags_for(ev, lambda t: 9.5), ev)
        self.assertLessEqual(f["offset_lo"], f["offset"])
        self.assertLessEqual(f["offset"], f["offset_hi"])
        # 120 words pin it far closer than the second the count alone allows ...
        self.assertAlmostEqual(f["offset"], 9.5, delta=0.3)
        # ... and the truth is inside what the fit says it could be.
        self.assertLessEqual(f["offset_lo"], 9.5)
        self.assertGreaterEqual(f["offset_hi"], 9.5)
        self.assertLessEqual(f["offset_hi"] - f["offset_lo"], 1.5)
        self.assertGreaterEqual(f["offset_hi"] - f["offset_lo"], 2 * slotfit.MIN_SLACK_S - 1e-9)

    def test_two_hearings_of_one_film_agree(self):
        """The Mac and the Ally heard Drive with the same words a few hundredths apart and a
        handful each that the other missed."""
        ev = film(n=50, seed=11)
        tags = tags_for(ev, lambda t: 10.2)
        rnd = random.Random(5)
        def hearing(missed):
            out = []
            for i, e in enumerate(ev):
                if i % 9 == missed:
                    continue
                d = rnd.uniform(-0.05, 0.05)
                out.append(dict(e, start=e["start"] + d, end=e["end"] + d))
            return out
        a, b = slotfit.fit(tags, hearing(0)), slotfit.fit(tags, hearing(4))
        self.assertAlmostEqual(a["offset"], b["offset"], delta=0.4)
        for f in (a, b):
            self.assertLessEqual(f["offset_lo"], 10.2)
            self.assertGreaterEqual(f["offset_hi"], 10.2)

    def test_a_word_with_no_exact_time_does_not_steer_the_offset(self):
        """A word read in the subtitles has its line's time, and whisper gives some words two
        seconds: both still say the file is the right cut, neither says where to the tenth."""
        ev = film(n=50, seed=11)
        tags = tags_for(ev, lambda t: 10.2)
        clean = slotfit.fit(tags, ev)
        rough = []
        for i, e in enumerate(ev):
            if i % 6 == 0:
                rough.append(dict(e, start=e["start"] - 1.4, end=e["end"], heard=False))
            elif i % 6 == 3:
                rough.append(dict(e, start=e["start"] - 1.6, end=e["end"] + 0.4))
            else:
                rough.append(e)
        f = slotfit.fit(tags, rough)
        self.assertEqual(f["verdict"], "fits")
        self.assertAlmostEqual(f["offset"], clean["offset"], delta=0.3)
        self.assertLessEqual(f["offset_lo"], 10.2)
        self.assertGreaterEqual(f["offset_hi"], 10.2)

    def test_too_few_exact_words_leaves_the_offset_wide(self):
        ev = [dict(e, heard=False) for e in film(n=40, seed=2)]
        f = slotfit.fit(tags_for(ev, lambda t: 3.0), ev)
        self.assertEqual(f["verdict"], "fits")
        self.assertAlmostEqual(f["offset_hi"] - f["offset"], slotfit.UNREFINED_SLACK_S)
        self.assertAlmostEqual(f["offset"] - f["offset_lo"], slotfit.UNREFINED_SLACK_S)

    def test_a_scene_is_covered_at_every_offset_the_fit_allows(self):
        f = {"scale": 1.0, "offset": 10.0, "offset_lo": 9.7, "offset_hi": 10.4}
        lo, hi = slotfit.slot_window(f, 600, 612, pad=0.0)
        self.assertAlmostEqual(lo, 609.7)
        self.assertAlmostEqual(hi, 628.4)
        # a fit recorded before the span existed is read as it always was
        self.assertEqual(slotfit.slot_window({"scale": 1.0, "offset": 10.0}, 600, 612, pad=0.0),
                         (610.0, 628.0))
        # garbage is never a narrower window than the offset itself
        bad = {"scale": 1.0, "offset": 10.0, "offset_lo": 11.0, "offset_hi": "x"}
        self.assertEqual(slotfit.slot_window(bad, 600, 612, pad=0.0), (610.0, 628.0))

    def test_a_word_at_the_edge_of_its_slot_is_still_pinned(self):
        """The slot's end moves with the offset's span, so a word the estimate would put a tenth
        outside its slot is found, not muted as a six-second stretch."""
        f = {"scale": 1.0, "offset": 10.0, "offset_lo": 9.6, "offset_hi": 10.4, "verdict": "fits"}
        tags = [{"tag_id": 1, "leaf_id": 61, "mapped_to": "language", "start": 600, "end": 600}]
        late = [{"start": 616.8, "end": 617.1, "base": "fuck"}]
        self.assertEqual(len(slotfit.assign(tags, late, f)[0]["events"]), 1)
        early = [{"start": 609.2, "end": 609.5, "base": "fuck"}]
        self.assertEqual(len(slotfit.assign(tags, early, f)[0]["events"]), 1)

    def test_a_word_read_not_heard_is_marked(self):
        lx = lexicon.Lexicon()
        words = [{"text": "hell", "start_cs": 1000, "end_cs": 1040},
                 {"text": "fuck", "start_cs": 1200, "end_cs": 1230, "sources": ["subtitle"]},
                 {"text": "fuck", "start_cs": 1400, "end_cs": 1430, "sources": ["asr", "subtitle"]}]
        self.assertEqual([e["heard"] for e in slotfit.word_events(words, lx)], [True, False, True])


LX = lexicon.Lexicon()


class SpelledTests(unittest.TestCase):
    def test_a_marked_word_in_y_is_found_when_several_are_named(self):
        """The Trial of the Chicago 7, 2026-12-30: "fairy" marked, "fairies" said, and the tag kept its slot."""
        find = lambda word, line: slotfit.marked_phrases(line.split(), ("slur",), (word,))
        self.assertEqual(find("fairy", "these little fairies to be"), [(2, 2)])
        self.assertEqual(find("fairy", "a little fairy to be"), [(2, 2)])
        self.assertEqual(find("gypsy", "the gypsies are here"), [(1, 1)])
        self.assertEqual(find("boy", "the boies are here"), [])             # a vowel before it: "boys"
        self.assertEqual(find("boy", "the boys are here"), [(1, 1)])
        self.assertEqual(find("fairy", "that is fair of you"), [])
        self.assertFalse(slotfit._fits("fairy", "fairies", ""))             # the word itself and no form of it

    """What a word is worth that no list has and a description spells (slotfit.SPELLED): on the scale of
    lexicon.DEFAULT_ENTRIES, so a level can keep "screw" and mute "penis"."""

    def _muted(self, description, tier):
        import vidalign
        what, written = slotfit.meaning(description)
        self.assertEqual(what, "word", description)
        bases, whole = slotfit.spelled(written)
        return vidalign._would_mute(bases, LX, tier) if whole else None

    def test_every_level_of_the_table_is_on_the_scale(self):
        for base, (category, severity) in slotfit.SPELLED.items():
            self.assertIn(category, lexicon.TIERS["G"], base)
            self.assertIn(severity, range(1, 6), base)
            self.assertIsNone(LX.match(base), "%s is on the list, which says what it is worth" % base)
            for tier in lexicon.TIERS:
                if category == "slur":
                    import vidalign
                    self.assertTrue(vidalign._would_mute((base,), LX, tier), (base, tier))
        for form in slotfit.ONLY_WHERE_WRITTEN.union(*slotfit.ONLY_WHERE_MARKED.values()):
            self.assertTrue(slotfit.spelled(tuple(form.split()))[1], "%s has no level" % form)

    def test_what_each_level_does_with_them(self):
        for description, g, pg, pg13 in (
                ("scr*w", 1, 0, 0), ("screwed", 1, 0, 0), ("bl**dy", 1, 0, 0), ("b*lls", 1, 0, 0),
                ("shut up", 1, 0, 0), ("st*pid", 1, 0, 0), ("gosh", 1, 0, 0), ("b*tt", 1, 0, 0),
                ("l*rd", 1, 1, 0), ("p*n*s", 1, 1, 0), ("boobs", 1, 1, 0), ("n*ppl*s", 1, 1, 0),
                ("sk*nk", 1, 1, 1), ("masturbating", 1, 1, 1), ("Jew", 1, 1, 1), ("g*y", 1, 1, 1),
                ("scr*w you", 1, 0, 0), ("th* h*ll", 1, 0, 0), ("*h m* g*d", 1, 1, 0),
                ("g*d d*mn", 1, 1, 1), ("bl**dy b*st*rd", 1, 1, 0), ("f-word", 1, 1, 1)):
            for tier, want in (("G", g), ("PG", pg), ("PG-13", pg13)):
                self.assertEqual(self._muted(description, tier), bool(want), (description, tier))

    def test_a_word_that_says_nothing_is_not_read_as_one_that_does(self):
        """"g**d g*d" was "geed" beside God, and muted where God alone is let through."""
        self.assertEqual(slotfit.spelled(("g**d", "g*d")), (frozenset(("god",)), True))
        self.assertEqual(slotfit.spelled(("g*sh", "d*rn*d"))[0], frozenset(("gosh", "darn")))

    def test_a_word_nobody_knows_is_not_weighed(self):
        for d in ("bags of sand", "bl**dy fr*nch", "eggplant", "it", "*h m*", "scr*w ***"):
            self.assertFalse(slotfit.spelled(slotfit.meaning(d)[1])[1], d)
            self.assertIsNone(self._muted(d, "PG"))
        self.assertEqual(slotfit.spelled(("bl**dy", "fr*nch"))[0], frozenset(("bloody",)))
        self.assertEqual(slotfit.spelled(()), (frozenset(), False))

    def test_a_star_is_one_letter_and_our_own_list_goes_first(self):
        self.assertEqual(slotfit.spelled(("d*ck",)), (frozenset(("dick",)), True))
        self.assertEqual(slotfit.spelled(("b*tt",)), (frozenset(("butt",)), True))
        self.assertFalse(slotfit.spelled(("scr*",))[1])


if __name__ == "__main__":
    unittest.main()
