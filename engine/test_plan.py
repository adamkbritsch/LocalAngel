#!/usr/bin/python3
"""Tests for engine/plan.py — the decisions made before anything is processed (2026-12-27)."""
import unittest

import lexicon
import plan
import segmap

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
    _tag(11, "nudity", 13, "Kissing", 900, 906),
    _tag(12, "unmapped", 33, "Credits & Extras"),
]


def _card(category="language", tags=None, text="", **kw):
    m = {"category": category, "decision": "pending", "text": text, "suggested_decision": "mute"}
    if tags is not None:
        m["vidangel"] = {"tags": tags, "confirmed": True}
    m.update(kw)
    return m


class CustomTests(unittest.TestCase):
    """The custom filters: what the edition's name says after its tier (user-dictated
    2026-12-27: "{edition - PG, followed by any custom filters}")."""

    def test_every_default_is_no_custom_filter(self):
        for p in (None, {}, {"groups": {}, "tags": {}}, "nonsense", 7):
            self.assertEqual(plan.custom(TAGS, p, LX, "PG"), {"also": [], "keeps": []}, p)

    def test_saving_the_defaults_back_is_still_no_custom_filter(self):
        """The app sends every switch on Start, not only the ones that were moved."""
        groups = {r["key"]: r["default"] for r in plan.summary(TAGS, "PG", LX)}
        self.assertEqual(plan.custom(TAGS, {"groups": groups}, LX, "PG"), {"also": [], "keeps": []})

    def test_a_word_the_tier_keeps_switched_on_is_also(self):
        hell = plan.group_of(TAGS[2])["key"]
        self.assertEqual(plan.custom(TAGS, {"groups": {hell: "mute"}}, LX, "PG"),
                         {"also": ["h--l"], "keeps": []})

    def test_a_scene_switched_off_is_kept_and_a_kiss_switched_on_is_also(self):
        got = plan.custom(TAGS, {"groups": {"scene:Graphic Violence": "keep",
                                            "scene:Kissing": "filter"}}, LX, "PG")
        self.assertEqual(got, {"also": ["Kissing"], "keeps": ["Graphic Violence"]})

    def test_the_same_switches_are_not_custom_at_a_tier_that_starts_them_there(self):
        self.assertEqual(plan.custom(TAGS, {"groups": {"scene:Kissing": "filter"}}, LX, "G"),
                         {"also": [], "keeps": []})

    def test_a_family_of_words_is_one_name_with_no_comma_in_it(self):
        fam = plan.group_of(TAGS[3])
        got = plan.custom(TAGS, {"groups": {fam["key"]: "keep"}}, LX, "PG")
        self.assertEqual(len(got["keeps"]), 1)
        self.assertNotIn(",", got["keeps"][0])
        self.assertIn("godd--n", got["keeps"][0])

    def test_a_single_entry_switched_against_its_row_is_counted_under_it(self):
        got = plan.custom(TAGS, {"tags": {"1": "keep", "11": "filter"}}, LX, "PG")
        self.assertEqual(got, {"also": ["1 of Kissing"], "keeps": ["1 of f--k"]})

    def test_a_single_entry_that_agrees_with_its_row_is_not_custom(self):
        self.assertEqual(plan.custom(TAGS, {"tags": {"1": "mute"}}, LX, "PG"),
                         {"also": [], "keeps": []})

    def test_a_choice_that_is_not_one_of_the_rows_is_ignored(self):
        self.assertEqual(plan.custom(TAGS, {"groups": {"scene:Sex": "mute", "word:fuck": "filter"}},
                                     LX, "PG"), {"also": [], "keeps": []})


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.rows = plan.summary(TAGS, "PG", LX)
        self.by = {r["key"]: r for r in self.rows}

    def test_one_row_per_choice_language_first(self):
        self.assertEqual([r["category"] for r in self.rows][:4], ["language"] * 4)
        self.assertEqual(self.rows[-1]["category"], "violence")
        self.assertNotIn("scene:Credits & Extras", self.by)    # credits are not the film
        self.assertEqual(self.by["word:fuck"]["count"], 2)

    def test_leaves_that_share_a_word_are_one_choice(self):
        """VidAngel files "goddamn" under leaf 60 AND leaf 81."""
        self.assertEqual(plan.group_of(TAGS[3])["key"], plan.group_of(TAGS[4])["key"])
        fam = self.by[plan.group_of(TAGS[3])["key"]]
        self.assertEqual(fam["count"], 2)
        self.assertIn("goddamn", fam["title"])

    def test_every_filter_has_a_switch_and_starts_where_the_tier_puts_it(self):
        """User-dictated 2026-12-27: the experience mirrors VidAngel's, where every filter can be
        switched. A word the tier keeps used to be `locked` (nothing to act on); now it is a
        switch that starts off."""
        self.assertEqual(self.by["word:fuck"]["default"], "mute")
        self.assertEqual(self.by["word:hell"]["default"], "keep")
        self.assertEqual([r["locked"] for r in self.rows], [False] * len(self.rows))
        self.assertEqual(self.by["word:hell"]["actions"], ["mute", "keep"])
        self.assertEqual(self.by["words:Sexual Reference"]["default"], "mute")
        # A scene is filtered or kept. Black screen or skip is not a choice (dialogue.py).
        self.assertEqual(self.by["scene:Sex"]["default"], "filter")
        self.assertEqual(self.by["scene:Sex"]["actions"], ["filter", "keep"])

    def test_a_kiss_is_offered_and_is_off_above_g(self):
        self.assertEqual(self.by["scene:Kissing"]["default"], "keep")
        g = {r["key"]: r for r in plan.summary(TAGS, "G", LX)}
        self.assertEqual(g["scene:Kissing"]["default"], "filter")
        self.assertEqual(plan.action_for({}, TAGS[10], LX, "PG"), "keep")
        self.assertEqual(plan.action_for({"groups": {"scene:Kissing": "filter"}}, TAGS[10], LX, "PG"),
                         "filter")

    def test_drugs_and_alcohol_is_offered_and_is_on_at_every_tier(self):
        """VidAngel offers the heading, so it is offered here; MEASURED 2026-12-28 on Pulp
        Fiction (7 tags, 120 s) it had no switch and a G edition kept every one. The heading
        does not tell a drink from a needle, so it starts on at all three tiers."""
        tags = TAGS + [_tag(30, "violence", 12, "Drugs & Alcohol", 1848, 1866)]
        for tier in ("G", "PG", "PG-13"):
            by = {r["key"]: r for r in plan.summary(tags, tier, LX)}
            row = by["scene:Drugs & Alcohol"]
            self.assertEqual((row["default"], row["title"], row["count"], row["seconds"]),
                             ("filter", "Drugs & Alcohol", 1, 24.0), tier)
            self.assertEqual(row["actions"], ["filter", "keep"])

    def test_what_is_not_language_sex_or_violence_has_a_shelf_of_its_own(self):
        """A drug scene and a medical one are not violence. They ride in the engine's violence
        bucket (vidangel.ROOT_MAP) and sat on the Violence shelf for it."""
        tags = TAGS + [_tag(30, "violence", 12, "Drugs & Alcohol", 1848, 1866),
                       _tag(31, "violence", 30, "Medical & Body Process", 3264, 3288)]
        by = {r["key"]: r for r in plan.summary(tags, "PG", LX)}
        self.assertEqual(by["scene:Drugs & Alcohol"]["section"], "Other")
        self.assertEqual(by["scene:Medical & Body Process"]["section"], "Other")
        self.assertEqual(by["scene:Graphic Violence"]["section"], "Violence")
        self.assertEqual(by["scene:Non-graphic Violence"]["section"], "Violence")
        self.assertEqual(plan.SECTIONS, ("Language", "Sex & Nudity", "Violence", "Other"))
        # A shelf's rows stay together in what the engine sends.
        order = [r["section"] for r in plan.summary(tags, "PG", LX)]
        self.assertEqual(order, sorted(order, key=plan.SECTIONS.index))

    def test_a_scene_with_no_heading_has_a_switch_and_is_on_at_every_tier(self):
        """What VidAngel marks and its free list never names (vidangel.UNNAMED_LEAVES). Nobody
        can say how strong it is, so it is filtered at all three tiers; one switch lets it
        back in."""
        tags = TAGS + [dict(_tag(40, "violence", 13, "", 5262, 5268), type="audiovisual"),
                       dict(_tag(41, "violence", 17, "", 3636, 3654), type="audiovisual")]
        for tier in ("G", "PG", "PG-13"):
            by = {r["key"]: r for r in plan.summary(tags, tier, LX)}
            row = by["scene:unnamed"]
            self.assertEqual((row["title"], row["root"], row["section"], row["default"],
                              row["count"], row["seconds"]),
                             ("Other marked scenes", "Other marked scenes", "Other", "filter",
                              2, 36.0), tier)
            self.assertEqual([t["id"] for t in row["tags"]], ["41", "40"])
        self.assertEqual(plan.action_for({}, tags[-1], LX, "PG-13"), "filter")
        self.assertEqual(plan.action_for({"groups": {"scene:unnamed": "keep"}}, tags[-1], LX, "G"),
                         "keep")
        self.assertEqual(plan.custom(tags, {"groups": {"scene:unnamed": "keep"}}, LX, "PG"),
                         {"also": [], "keeps": ["Other marked scenes"]})

    def test_damn_goddamn_and_god_are_one_switch_on_at_every_level(self):
        """MEASURED 2026-12-28 on Drive's PG-13 page: the row "damn, goddamn, god" started on,
        for two "Oh my God"s, at a level whose word table keeps God. VidAngel files goddamn
        under two leaves (60 and 81) that also carry damn and God, nothing before the scan
        says which word a tag is, and a switch that is on mutes everything under it. So the
        one switch starts on wherever the level mutes ANY of its words: the cautious side,
        and what the page says of each level (web/words.js LEVEL_SAYS). It is the only switch
        whose words the level table ranks differently; this test fails when another appears."""
        would = plan.vidalign._would_mute
        mixed = {}
        for _leaf, (key, _title, kinds) in plan.FAMILIES.items():
            for tier in ("G", "PG", "PG-13"):
                if len(set(would((k,), LX, tier) for k in kinds)) > 1:
                    mixed.setdefault(key, set()).add(tier)
        self.assertEqual(mixed, {"word:damn": {"PG", "PG-13"}})
        tags = [_tag(1, "language", 60, "Profanity"), _tag(2, "language", 81, "Blasphemy")]
        for tier in ("G", "PG", "PG-13"):
            (row,) = plan.summary(tags, tier, LX)
            self.assertEqual((row["key"], row["count"], row["default"]), ("word:damn", 2, "mute"),
                             tier)

    def test_immodesty_has_its_own_switch_and_is_left_in_at_pg13(self):
        """A T-shirt and a shirtless man are what a PG-13 film shows. MEASURED 2026-12-28 on
        Pulp Fiction: 138 s of the film, the scene where the watch is found missing among
        them, were black at every tier under "Nudity"."""
        tags = TAGS + [dict(_tag(50, "nudity", 46, "Nudity & Immodesty", 4992, 5004),
                            type="audiovisual"),
                       dict(_tag(51, "nudity", 42, "Nudity & Immodesty", 4962, 4968),
                            type="audiovisual")]
        want = {"G": "filter", "PG": "filter", "PG-13": "keep"}
        for tier in ("G", "PG", "PG-13"):
            by = {r["key"]: r for r in plan.summary(tags, tier, LX)}
            row = by["immodesty:Nudity & Immodesty"]
            self.assertEqual((row["title"], row["root"], row["section"], row["count"],
                              row["default"]),
                             ("Nudity & Immodesty, immodesty", "Nudity & Immodesty",
                              "Sex & Nudity", 1, want[tier]), tier)
            # nudity itself is filtered at every tier
            self.assertEqual(by["scene:Nudity & Immodesty"]["default"], "filter", tier)
            self.assertNotIn("50", [t["id"] for t in by["scene:Nudity & Immodesty"]["tags"]])
        self.assertEqual(plan.action_for({}, tags[-2], LX, "PG-13"), "keep")
        self.assertEqual(plan.action_for({}, tags[-1], LX, "PG-13"), "filter")
        self.assertEqual([t["tag_id"] for t in plan.filtered_tags(tags, {}, LX, "PG-13")
                          if t["tag_id"] in (50, 51)], [51])

    def test_non_graphic_violence_is_left_in_at_pg13(self):
        """A PG-13 edition is held to PG-13: violence VidAngel itself files below graphic is
        the violence a PG-13 film has (dialogue.MILD_VIOLENCE_LABELS, user-dictated
        2026-12-27: "graphic violence that's pg-13 level violence and below"). Until
        2026-12-28 the three tiers differed by words alone: every marked scene but a kiss
        was black at PG-13 exactly as at G."""
        want = {"G": "filter", "PG": "filter", "PG-13": "keep"}
        for tier, default in want.items():
            by = {r["key"]: r for r in plan.summary(TAGS, tier, LX)}
            self.assertEqual(by["scene:Non-graphic Violence"]["default"], default, tier)
            self.assertEqual(by["scene:Graphic Violence"]["default"], "filter", tier)
        self.assertEqual(plan.action_for({}, TAGS[9], LX, "PG-13"), "keep")
        self.assertEqual(plan.action_for({"groups": {"scene:Non-graphic Violence": "filter"}},
                                         TAGS[9], LX, "PG-13"), "filter")
        self.assertEqual(plan.custom(TAGS, {"groups": {"scene:Non-graphic Violence": "filter"}},
                                     LX, "PG-13"), {"also": ["Non-graphic Violence"], "keeps": []})

    def test_a_row_is_laid_out_the_way_vidangel_files_it(self):
        """The shelf it sits on, VidAngel's own heading, and every single entry under it."""
        f = self.by["word:fuck"]
        self.assertEqual((f["section"], f["root"]), ("Language", "Profanity"))
        self.assertEqual([t["id"] for t in f["tags"]], ["1", "2"])
        self.assertEqual((f["tags"][0]["start"], f["tags"][0]["end"]), (600.0, 612.0))
        self.assertEqual(self.by["scene:Sex"]["section"], "Sex & Nudity")
        self.assertEqual(self.by["scene:Graphic Violence"]["section"], "Violence")
        self.assertEqual({r["section"] for r in self.rows} - set(plan.SECTIONS), set())

    def test_scene_seconds_count_the_slot_each_timestamp_can_mean(self):
        self.assertEqual(self.by["scene:Graphic Violence"]["seconds"], 6.0)
        self.assertEqual(self.by["scene:Sex"]["seconds"], 18.0)

    def test_childish_language_is_offered_and_is_off_above_g(self):
        """A heading VidAngel offers (Pulp Fiction has three), so it has a switch here. Its tags
        name no word the lexicon lists, and "a word nobody can name is muted" would have put
        six-second mutes on "butt" in a PG edition."""
        tags = [_tag(30, "language", 990, "Childish Language", 60, 60),
                _tag(31, "language", 999, "Sexual Reference", 66, 66)]
        pg = {r["key"]: r for r in plan.summary(tags, "PG", LX)}
        self.assertEqual(pg["words:Childish Language"]["default"], "keep")
        self.assertEqual(pg["words:Sexual Reference"]["default"], "mute")
        g = {r["key"]: r for r in plan.summary(tags, "G", LX)}
        self.assertEqual(g["words:Childish Language"]["default"], "mute")

    def test_an_unheard_word_the_filters_keep_is_not_listened_for_again(self):
        """Hearing a slot again costs a transcription, and its only use is a card to mute. A
        marked word nobody heard, under a filter that is OFF, needs neither (Pulp Fiction at PG:
        "ass" 41 times and "hell" 6, kept)."""
        tags = [_tag(1, "language", 61, "Profanity"), _tag(3, "language", 62, "Profanity"),
                _tag(30, "language", 990, "Childish Language", 60, 60)]
        rows = [{"tag_id": 1, "events": []}, {"tag_id": 3, "events": []},
                {"tag_id": 30, "events": []}, {"tag_id": 77, "events": []}]
        self.assertEqual(plan.unheard_wanted(rows, [0, 1, 2, 3], tags, {}, LX, "PG"), [0, 3])
        on = {"groups": {"word:hell": "mute"}, "tags": {"30": "mute"}}
        self.assertEqual(plan.unheard_wanted(rows, [0, 1, 2, 3], tags, on, LX, "PG"), [0, 1, 2, 3])
        # No filters chosen: nothing is known to be kept, so every one is still heard again.
        self.assertEqual(plan.unheard_wanted(rows, [0, 1, 2], tags, None, LX, "PG"), [0, 1, 2])
        self.assertEqual(plan.unheard_wanted(None, None, None, {}, LX, "PG"), [])

    def test_a_tag_is_filed_by_its_heading_and_by_what_vidangel_takes_away(self):
        """A scene heading's tag that is sound only is a mute on its own shelf: its own switch,
        because what it does to the film is different from the rest of its heading. A WORD
        heading's tag is a word whatever VidAngel takes there (user-dictated 2026-12-28: "the
        picture should never black out when the only trigger is a swear word"): it is counted
        with its word and has no row of its own."""
        tags = TAGS + [dict(_tag(20, "language", 61, "Profanity", 1878, 1884), type="audiovisual"),
                       dict(_tag(21, "nudity", 46, "Sex", 6036, 6036), type="audio"),
                       dict(_tag(22, "nudity", 46, "Sex", 6090, 6090), type="audio"),
                       dict(_tag(23, "nudity", 13, "Kissing", 950, 950), type="audio")]
        by = {r["key"]: r for r in plan.summary(tags, "PG", LX)}
        self.assertNotIn("scene:Profanity", by)
        self.assertEqual([r["title"] for r in by.values() if "black screen" in r["title"]], [])
        word = by["word:fuck"]
        self.assertEqual((word["kind"], word["section"], word["count"]), ("word", "Language", 3))
        self.assertIn("20", [str(t["id"]) for t in word["tags"]])
        self.assertEqual(plan.group_of(tags[len(TAGS)]),
                         plan.group_of(_tag(20, "language", 61, "Profanity", 1878, 1884)))
        heard = by["sound:Sex"]
        self.assertEqual((heard["kind"], heard["section"], heard["root"], heard["count"]),
                         ("sound", "Sex & Nudity", "Sex", 2))
        self.assertEqual((heard["default"], heard["actions"]), ("mute", ["mute", "keep"]))
        self.assertEqual(heard["seconds"], 0.0)          # no black screen: nothing to add up
        self.assertEqual(heard["title"], "Sex, sound only")
        # The rest of the scene heading is where it was.
        self.assertEqual(by["scene:Sex"]["count"], 1)
        # A kiss that is only heard starts off wherever a kiss that is seen does.
        self.assertEqual(by["sound:Kissing"]["default"], "keep")

    def test_a_gesture_under_sex_is_its_own_row(self):
        """It does something different to the film from the rest of its heading (it keeps the
        sound while somebody speaks), and it IS something different: Drive's one entry under
        Sex is a raised middle finger (live-caught 2026-12-27), and the row said "Sex"."""
        import vidangel
        tags = TAGS + [dict(_tag(30, "nudity", 25, "Sex", 1266, 1266), type="audiovisual"),
                       dict(_tag(31, "nudity", 25, "Sex", 3216, 3216), type="audiovisual")]
        by = {r["key"]: r for r in plan.summary(tags, "PG", LX)}
        g = by["gesture:Sex"]
        self.assertEqual((g["kind"], g["section"], g["root"], g["count"]),
                         ("scene", "Sex & Nudity", "Sex", 2))
        self.assertEqual((g["default"], g["actions"]), ("filter", ["filter", "keep"]))
        self.assertEqual(g["title"], "Sex, crude gesture")
        self.assertEqual(g["seconds"], 12.0)             # a black screen each: one slot
        self.assertEqual([t["id"] for t in g["tags"]], ["30", "31"])
        # the heading's own scenes are counted without them
        self.assertEqual(by["scene:Sex"]["count"], 1)
        # and its switch is its own
        off = {"groups": {"gesture:Sex": "keep"}}
        self.assertEqual(plan.action_for(off, tags[-1], LX, "PG"), "keep")
        self.assertEqual(plan.action_for(off, TAGS[6], LX, "PG"), "filter")
        self.assertEqual(plan.custom(tags, off, LX, "PG")["keeps"], ["Sex crude gesture"])

    def test_sexual_content_that_is_not_a_scene_is_its_own_row(self):
        """The same reason as the gesture's: it is a different thing (Pulp Fiction's leaf 36:
        a bar, a blown skirt, two men tied to chairs) and it keeps its sound while somebody
        speaks, which a sex scene never does."""
        tags = TAGS + [dict(_tag(30, "nudity", 36, "Sex", 1470, 1482), type="audiovisual"),
                       dict(_tag(31, "nudity", 36, "Sex", 2562, 2568), type="audiovisual"),
                       dict(_tag(32, "nudity", 25, "Sex", 3216, 3216), type="audiovisual")]
        by = {r["key"]: r for r in plan.summary(tags, "PG", LX)}
        g = by["content:Sex"]
        self.assertEqual((g["kind"], g["section"], g["root"], g["count"]),
                         ("scene", "Sex & Nudity", "Sex", 2))
        self.assertEqual((g["default"], g["actions"]), ("filter", ["filter", "keep"]))
        self.assertEqual(g["title"], "Sex, sexual content")
        self.assertEqual([t["id"] for t in g["tags"]], ["30", "31"])
        self.assertEqual(by["scene:Sex"]["count"], 1)
        self.assertEqual(by["gesture:Sex"]["count"], 1)
        off = {"groups": {"content:Sex": "keep"}}
        self.assertEqual(plan.action_for(off, tags[-3], LX, "PG"), "keep")
        self.assertEqual(plan.action_for(off, tags[-1], LX, "PG"), "filter")
        self.assertEqual(plan.action_for(off, TAGS[6], LX, "PG"), "filter")
        self.assertEqual(plan.custom(tags, off, LX, "PG")["keeps"], ["Sex sexual content"])

    def test_garbage_is_total(self):
        self.assertEqual(plan.summary(None, "PG", LX), [])
        self.assertEqual(plan.summary(["x", {}, {"mapped_to": "nudity", "start": "q"}], "PG", LX)[0]
                         ["count"], 1)
        self.assertIsNone(plan.group_of("x"))


class CardingTests(unittest.TestCase):
    def test_chosen_filters_card_every_listed_word_and_no_plan_cards_the_tier(self):
        self.assertEqual(plan.card_tier(plan.normalize({}), "PG"), lexicon.EVERY)
        self.assertEqual(plan.card_tier(None, "PG"), "PG")
        # EVERY is not a tier anyone picks: it mutes each category from its mildest word.
        self.assertEqual(set(lexicon.TIERS[lexicon.EVERY].values()), {1})
        self.assertEqual(set(lexicon.TIERS[lexicon.EVERY]), set(lexicon.TIERS["PG"]))
        import segmap
        self.assertNotIn(lexicon.EVERY, segmap.TIERS)

    def test_every_word_is_flagged_at_the_carding_tier(self):
        words = [{"text": "hell", "start_cs": 0, "end_cs": 10}, {"text": "fuck", "start_cs": 20, "end_cs": 30}]
        self.assertEqual([r[1]["text"] for r in LX.flagged(words, "PG")], ["fuck"])
        self.assertEqual([r[1]["text"] for r in LX.flagged(words, lexicon.EVERY)], ["hell", "fuck"])

    def test_cards_the_tier_keeps_are_pruned_when_the_choices_cannot_be_applied(self):
        hell = LX.match("hell")
        fuck = LX.match("fuck")
        ms = [{"category": "language", "label": hell[0], "severity": hell[1], "text": "hell"},
              {"category": "language", "label": fuck[0], "severity": fuck[1], "text": "fuck"},
              {"category": "language", "label": "innuendo", "severity": 1, "text": "a line"},
              {"category": "nudity", "label": "Sex", "severity": 1}]
        kept = plan.prune_to_tier(ms, "PG")
        self.assertEqual([m.get("text") or m["label"] for m in kept], ["fuck", "a line", "Sex"])
        self.assertEqual(len(plan.prune_to_tier(ms, "G")), 4)
        self.assertEqual(plan.prune_to_tier(None, "PG"), [])

    def test_a_scene_switched_off_is_left_out_before_scenes_are_merged(self):
        """Marked scenes that touch become one black stretch (vidalign.visual_spans), so a scene
        that is off must be dropped from the list first. Word tags all stay: a kept word is
        still pinned, so its card can say kept."""
        p = plan.normalize({"tags": {"9": "keep"}})
        left = plan.filtered_tags(TAGS, p, LX, "PG")
        ids = [t["tag_id"] for t in left]
        self.assertNotIn(9, ids)                       # the one switched off
        self.assertNotIn(11, ids)                      # a kiss: off at PG by default
        self.assertIn(10, ids)
        self.assertEqual([i for i in ids if i <= 6], [1, 2, 3, 4, 5, 6])
        self.assertIn(11, [t["tag_id"] for t in plan.filtered_tags(TAGS, p, LX, "G")])


class NormalizeTests(unittest.TestCase):
    def test_no_plan_and_an_empty_plan_are_different(self):
        self.assertIsNone(plan.normalize(None))
        self.assertIsNone(plan.normalize("filter everything"))
        self.assertEqual(plan.normalize({}), {"groups": {}, "tags": {}})

    def test_every_switch_of_a_long_list_is_kept(self):
        tags = {str(n): "mute" for n in range(2000)}
        self.assertEqual(plan.normalize({"tags": tags})["tags"], tags)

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

    def test_a_heard_word_with_no_choice_follows_the_tier(self):
        """Every listed word is a card now (card_tier), so "it is a card" no longer means "the
        tier mutes it": an untagged "hell" at PG is kept, and muted once its switch is on."""
        cards = [_card(text="hell"), _card(text="shit")]
        plan.decide(cards, TAGS, plan.normalize({}), LX, "PG")
        self.assertEqual([c["decision"] for c in cards], ["doesnt_count", "mute"])
        cards = [_card(text="hell")]
        plan.decide(cards, TAGS, plan.normalize({"groups": {"word:hell": "mute"}}), LX, "PG")
        self.assertEqual(cards[0]["decision"], "mute")
        cards = [_card(text="hell")]
        plan.decide(cards, TAGS, plan.normalize({}), LX, "G")
        self.assertEqual(cards[0]["decision"], "mute", "G mutes it without being asked")

    def test_a_single_entry_can_be_switched_against_its_kind(self):
        cards = [_card(tags=[3], text="hell"), _card(tags=[1], text="fuck"), _card(tags=[2], text="fuck")]
        p = plan.normalize({"groups": {"word:fuck": "mute"}, "tags": {"3": "mute", "2": "keep"}})
        plan.decide(cards, TAGS, p, LX, "PG")
        self.assertEqual([c["decision"] for c in cards], ["mute", "mute", "doesnt_count"])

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

    def test_a_sound_only_tag_mutes_and_a_word_vidangel_takes_the_picture_for_is_muted(self):
        tags = TAGS + [dict(_tag(20, "language", 61, "Profanity", 1878, 1884), type="audiovisual"),
                       dict(_tag(21, "nudity", 46, "Sex", 6036, 6036), type="audio")]
        heard = _card("language", [21], vidangel={"tags": [21], "sound_only": True})
        word = _card("language", [20], text="fuck")         # the tag, pinned to a heard word
        st = plan.decide([heard, word], tags, {}, LX, "PG")
        self.assertEqual((heard["decision"], word["decision"]), ("mute", "mute"))
        self.assertEqual((st["blackout"], st["blackout+mute"]), (0, 0))
        off = {"groups": {"word:fuck": "keep", "sound:Sex": "keep"}}
        heard, word = _card("language", [21]), _card("language", [20], text="fuck")
        plan.decide([heard, word], tags, off, LX, "PG")
        self.assertEqual([m["decision"] for m in (heard, word)], ["doesnt_count"] * 2)
        # A switch saved for the row it used to have changes nothing: the row is gone.
        word = _card("language", [20], text="fuck")
        plan.decide([word], tags, {"groups": {"scene:Profanity": "keep"}}, LX, "PG")
        self.assertEqual(word["decision"], "mute")

    def test_a_sound_tag_switched_off_makes_no_seed_and_a_word_tag_is_never_one(self):
        tags = [dict(_tag(20, "language", 61, "Profanity", 1878, 1884), type="audiovisual"),
                dict(_tag(21, "nudity", 46, "Sex", 6036, 6036), type="audio"),
                _tag(1, "language", 61, "Profanity")]
        off = {"groups": {"sound:Sex": "keep", "word:fuck": "keep"}}
        # Word tags all stay (a kept word is still pinned); neither of them can seed a scene.
        self.assertEqual([t["tag_id"] for t in plan.filtered_tags(tags, off, LX, "PG")], [20, 1])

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
