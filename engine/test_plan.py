#!/usr/bin/python3
"""Tests for engine/plan.py — the decisions made before anything is processed (2026-12-27)."""
import unittest

import lexicon
import plan

LX = lexicon.Lexicon()


def _tag(tag_id, mapped_to, leaf_id=None, root="", start=600, end=612):
    return {"tag_id": tag_id, "leaf_id": leaf_id, "leaf": "", "root": root,
            "mapped_to": mapped_to, "start": start, "end": end}


TAGS = [
    _tag(1, "language", 61, "Profanity"), _tag(2, "language", 61, "Profanity"),
    _tag(3, "language", 62, "Profanity"),                       # hell: PG keeps it
    _tag(4, "language", 60, "Profanity"), _tag(5, "language", 81, "Blasphemy"),   # one family
    _tag(6, "language", 999, "Sexual Reference"),               # a leaf nobody can name
    _tag(7, "nudity", 46, "Sex"), _tag(8, "nudity", 47, "Nudity & Immodesty"),
    _tag(9, "violence", 15, "Graphic Violence", 100, 100),
    _tag(10, "violence", 16, "Non-graphic Violence"),
    _tag(11, "unmapped", 13, "Kissing"),
]


def _card(category="language", tags=None, text="", **kw):
    m = {"category": category, "decision": "pending", "text": text, "suggested_decision": "mute"}
    if tags is not None:
        m["vidangel"] = {"tags": tags, "confirmed": True}
    m.update(kw)
    return m


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.rows = plan.summary(TAGS, "PG", LX)
        self.by = {r["key"]: r for r in self.rows}

    def test_one_row_per_choice_language_first(self):
        self.assertEqual([r["category"] for r in self.rows][:4], ["language"] * 4)
        self.assertEqual(self.rows[-1]["category"], "violence")
        self.assertNotIn("scene:Kissing", self.by)             # no filter for it: not offered
        self.assertEqual(self.by["word:fuck"]["count"], 2)

    def test_leaves_that_share_a_word_are_one_choice(self):
        """VidAngel files "goddamn" under leaf 60 AND leaf 81."""
        self.assertEqual(plan.group_of(TAGS[3])["key"], plan.group_of(TAGS[4])["key"])
        fam = self.by[plan.group_of(TAGS[3])["key"]]
        self.assertEqual(fam["count"], 2)
        self.assertIn("goddamn", fam["title"])

    def test_defaults_follow_the_tier_and_a_word_the_tier_keeps_is_locked(self):
        self.assertEqual((self.by["word:fuck"]["default"], self.by["word:fuck"]["locked"]),
                         ("mute", False))
        self.assertEqual((self.by["word:hell"]["default"], self.by["word:hell"]["locked"]),
                         ("keep", True))
        self.assertEqual(self.by["words:Sexual Reference"]["default"], "mute")
        # A scene is filtered or kept. Black screen or skip is not a choice (dialogue.py).
        self.assertEqual(self.by["scene:Sex"]["default"], "filter")
        self.assertEqual(self.by["scene:Sex"]["actions"], ["filter", "keep"])

    def test_scene_seconds_count_the_slot_each_timestamp_can_mean(self):
        self.assertEqual(self.by["scene:Graphic Violence"]["seconds"], 6.0)
        self.assertEqual(self.by["scene:Sex"]["seconds"], 18.0)

    def test_garbage_is_total(self):
        self.assertEqual(plan.summary(None, "PG", LX), [])
        self.assertEqual(plan.summary(["x", {}, {"mapped_to": "nudity", "start": "q"}], "PG", LX)[0]
                         ["count"], 1)
        self.assertIsNone(plan.group_of("x"))


class NormalizeTests(unittest.TestCase):
    def test_no_plan_and_an_empty_plan_are_different(self):
        self.assertIsNone(plan.normalize(None))
        self.assertIsNone(plan.normalize("filter everything"))
        self.assertEqual(plan.normalize({}), {"groups": {}, "tags": {}})

    def test_unknown_actions_are_dropped(self):
        got = plan.normalize({"groups": {"word:fuck": "mute", "scene:Sex": "explode", 3: "filter",
                                         "word:shit": "cut"},
                              "tags": {7: "keep", "8": None}, "junk": 1})
        self.assertEqual(got, {"groups": {"word:fuck": "mute", "3": "filter"}, "tags": {"7": "keep"}})


class DecideTests(unittest.TestCase):
    def test_every_tagged_card_gets_the_choice_for_its_kind(self):
        p = plan.normalize({"groups": {"scene:Non-graphic Violence": "keep", "word:fuck": "mute"}})
        cards = [_card(tags=[1], text="fuck"), _card("nudity", [7], suggested_decision="blackout"),
                 _card("violence", [9]), _card("violence", [10]), _card(tags=[6], text="")]
        st = plan.decide(cards, TAGS, p, LX, "PG")
        self.assertEqual([c["decision"] for c in cards],
                         ["mute", "blackout", "blackout+mute", "doesnt_count", "mute"])
        self.assertTrue(all(c["decision_source"] == "plan" for c in cards))
        self.assertEqual((st["decided"], st["left"], st["keep"]), (5, 0, 1))

    def test_an_empty_plan_is_every_default(self):
        cards = [_card(tags=[1]), _card("nudity", [8]), _card(tags=[3])]
        plan.decide(cards, TAGS, plan.normalize({}), LX, "PG")
        self.assertEqual([c["decision"] for c in cards], ["mute", "blackout+mute", "doesnt_count"])

    def test_a_tag_override_beats_its_group(self):
        p = plan.normalize({"groups": {"scene:Sex": "filter"}, "tags": {"7": "keep"}})
        cards = [_card("nudity", [7])]
        plan.decide(cards, TAGS, p, LX, "PG")
        self.assertEqual(cards[0]["decision"], "doesnt_count")

    def test_the_strongest_choice_wins_on_a_card_with_several_tags(self):
        p = plan.normalize({"groups": {"word:fuck": "keep"}})
        key = plan.group_of(TAGS[3])["key"]
        cards = [_card(tags=[1, 4], text="fuck goddamn")]
        plan.decide(cards, TAGS, p, LX, "PG")
        self.assertEqual(cards[0]["decision"], "mute")          # goddamn is still muted
        p["groups"][key] = "keep"
        plan.decide(cards, TAGS, p, LX, "PG")
        self.assertEqual(cards[0]["decision"], "doesnt_count")

    def test_a_heard_word_vidangel_did_not_tag_follows_the_choice_for_its_word(self):
        cards = [_card(text="shit"), _card(text="Fucking"), _card(text="zzz")]
        plan.decide(cards, TAGS, plan.normalize({"groups": {"word:fuck": "keep"}}), LX, "PG")
        self.assertEqual([c["decision"] for c in cards], ["mute", "doesnt_count", "mute"])

    def test_a_prayer_is_kept_unless_vidangel_tagged_it(self):
        cards = [_card(text="God", reverent=True, suggested_decision="doesnt_count"),
                 _card(tags=[5], text="God", reverent=True, suggested_decision="doesnt_count")]
        plan.decide(cards, TAGS, plan.normalize({}), LX, "PG")
        self.assertEqual([c["decision"] for c in cards], ["doesnt_count", "mute"])

    def test_a_detection_nobody_chose_is_left_for_review_and_an_edge_is_kept(self):
        cards = [_card("nudity"), _card("nudity", vidangel={"tags": [], "edge": True}),
                 _card("violence", [404])]
        st = plan.decide(cards, TAGS, plan.normalize({}), LX, "PG")
        self.assertEqual([c["decision"] for c in cards], ["pending", "doesnt_count", "pending"])
        self.assertEqual(st["left"], 2)
        self.assertIn("2 left for review", plan.describe(st))

    def test_a_scene_is_never_muted(self):
        cards = [_card("nudity", [7])]
        plan.decide(cards, TAGS, {"groups": {"scene:Sex": "mute"}, "tags": {}}, LX, "PG")
        self.assertEqual(cards[0]["decision"], "blackout+mute")

    def test_a_filtered_scene_takes_the_treatment_its_lines_call_for(self):
        """User-dictated 2026-12-27: the screen goes black; whether the sound goes too "depends
        on the subtitle transcripts attached to the moments". The card already opens with that
        reading (dialogue.annotate); the plan's only say is filter or keep."""
        cards = [_card("nudity", [7], suggested_decision="blackout"),
                 _card("nudity", [8], suggested_decision="blackout+mute"),
                 _card("violence", [9], suggested_decision="blackout")]
        st = plan.decide(cards, TAGS, plan.normalize({"groups": {"scene:Graphic Violence": "keep"}}),
                         LX, "PG")
        self.assertEqual([c["decision"] for c in cards],
                         ["blackout", "blackout+mute", "doesnt_count"])
        self.assertEqual((st["blackout"], st["blackout+mute"], st["keep"]), (1, 1, 1))
        self.assertEqual(plan.describe(st), "1 blacked out, 1 blacked out and muted, 1 kept")

    def test_nothing_is_ever_cut_out_not_even_a_word(self):
        """A stored "cut" from an older plan is not a choice any more: the word is muted."""
        self.assertEqual(plan.normalize({"groups": {"word:fuck": "cut"}})["groups"], {})
        cards = [_card(tags=[1], text="fuck")]
        plan.decide(cards, TAGS, {"groups": {"word:fuck": "cut"}, "tags": {}}, LX, "PG")
        self.assertEqual(cards[0]["decision"], "mute")

    def test_garbage_is_total(self):
        self.assertEqual(plan.decide(None, None, None, LX, "PG")["decided"], 0)
        self.assertEqual(plan.decide(["x", {}], ["y"], "z", None, None)["left"], 1)
        self.assertEqual(plan.describe(None), "")
        self.assertEqual(plan.describe({}), "nothing to filter")


if __name__ == "__main__":
    unittest.main()
