#!/usr/bin/python3
"""Tests for engine/plan.py — the decisions made before anything is processed (2026-12-27)."""
import unittest
from unittest import mock

import lexicon
import plan
import segmap
import slotfit
import vidangel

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
    """The custom filters: what the edition's name says after its tier (plan.py, decided
    2026-12-27)."""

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
                         {"also": ["h-ll"], "keeps": []})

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
        self.assertIn("godd-mn", got["keeps"][0])

    def test_a_single_entry_switched_against_its_row_is_counted_under_it(self):
        got = plan.custom(TAGS, {"tags": {"1": "keep", "11": "filter"}}, LX, "PG")
        self.assertEqual(got, {"also": ["Kissing"], "keeps": ["1 of f-ck"]}, "all of one is the whole row")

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

    def test_damn_goddamn_and_god_with_nothing_written_are_on_at_every_level(self):
        """MEASURED 2026-12-28 on Drive's PG-13 page: the row "damn, goddamn, god" started on,
        for two "Oh my God"s, at a level whose word table keeps God. VidAngel files goddamn
        under two leaves (60 and 81) that also carry damn and God. What its people wrote says which
        (StartsTests); where they wrote nothing, an entry starts on wherever the level mutes ANY of
        the row's words: the cautious side. It is the only row whose words the level table ranks
        differently; this test fails when another appears."""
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
        the violence a PG-13 film has (dialogue.MILD_VIOLENCE_LABELS, decided
        2026-12-27). Until
        2026-12-28 the three tiers differed by words alone: every marked scene but a kiss
        was black at PG-13 exactly as at G. Since 2026-12-30 this is what is done without Trust."""
        off = {"set": {"trust": False}}
        for tier, want in {"G": "filter", "PG": "filter", "PG-13": "keep"}.items():
            self.assertEqual([plan.action_for(off, TAGS[n], LX, tier) for n in (9, 8)], [want, "filter"], tier)
        self.assertEqual(plan.action_for({"groups": {"scene:Non-graphic Violence": "filter"}},
                                         TAGS[9], LX, "PG-13"), "filter")
        self.assertEqual(plan.custom(TAGS, dict(off, groups={"scene:Non-graphic Violence": "filter"}),
                                     LX, "PG-13"), {"also": ["Non-graphic Violence"], "keeps": [], "told": ["without trust"]})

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
        heading's tag is a word whatever VidAngel takes there (decided 2026-12-28: a swear word
        alone never takes the picture): it is counted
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


def _said(tag, description, **kw):
    return dict(tag, description=description, **kw)


class StartsTests(unittest.TestCase):
    """Where a switch starts is decided for each entry, by what VidAngel's people wrote of it (2026-12-29)."""

    def at(self, tag, p=None):
        return "".join("k" if plan.action_for(p, tag, LX, t) == "keep" else "F" for t in ("G", "PG", "PG-13"))

    def test_a_word_goes_by_the_word_that_was_written(self):
        for leaf, root, written, want in (
                (60, "Profanity", "d*mn", "Fkk"), (81, "Blasphemy", "G*d", "FFk"), (60, "Profanity", "g*dd*mn", "FFF"),
                (81, "Blasphemy", "G*d d*mn", "FFF"), (81, "Blasphemy", "*h m* G*d", "FFk"), (62, "Profanity", "th* h*ll", "Fkk"),
                (60, "Profanity", "", "FFF"), (999, "Childish Language", "t*ts", "FFF"), (999, "Childish Language", "d*rk", "Fkk"),
                (999, "Profanity", "b*st*rd", "FFk"), (999, "Profanity", "xx*xx", "FFF"), (999, "Sexual Reference", "", "FFF")):
            self.assertEqual(self.at(_said(_tag(1, "language", leaf, root), written)), want, (leaf, written))

    def test_god_beside_damn_in_one_slot_is_goddamn(self):
        """How VidAngel writes it: 642 of 1,428 "d*mn" on 276 films have a "G*d" in their own slot."""
        from vidangel import _mark_goddamns
        tags = [_said(_tag(1, "language", 60, "Profanity", 600), "d*mn"), _said(_tag(2, "language", 81, "Blasphemy", 600), "G*d"),
                _said(_tag(3, "language", 60, "Profanity", 606), "d*mn"), _said(_tag(4, "language", 81, "Blasphemy", 660), "G*d")]
        _mark_goddamns(tags)
        self.assertEqual([self.at(t) for t in tags], ["FFF", "FFF", "Fkk", "FFk"])

    def test_a_scene_goes_by_its_grade_and_by_its_row_where_there_is_none(self):
        """At G every scene is filtered that is not on Trust. A kiss is never judged where nobody put it there."""
        graphic, kiss = _tag(9, "violence", 15, "Graphic Violence"), _tag(11, "nudity", 13, "Kissing")
        for grade, want in (("G", "Fkk"), ("PG", "Fkk"), ("PG-13", "FFk"), ("R", "FFF"), (None, "FFF")):
            with mock.patch.object(plan, "_graded", return_value=grade):
                self.assertEqual((self.at(graphic), self.at(kiss)), (want, "Fkk"), grade)

    def test_the_real_judge_is_asked(self):
        """Our own sentence, of the kind the floor is for: a kiss that is more than one."""
        self.assertEqual(self.at(_said(_tag(11, "nudity", 13, "Kissing"), "Two naked people kiss.")), "FFF")

    def test_a_row_is_partly_on_and_the_scan_the_page_and_the_name_agree(self):
        tags = [_said(_tag(n, "violence", 15, "Graphic Violence", 100 * n), "x%d" % n) for n in (1, 2, 3)]
        with mock.patch.object(plan, "_graded", side_effect=lambda *a: {"x1": "PG", "x2": "R", "x3": "PG-13"}[a[-1]]):
            (row,) = plan.summary(tags, "PG", LX)
            self.assertEqual(([t["default"] for t in row["tags"]], row["default"]), (["keep", "filter", "filter"], "filter"))
            self.assertEqual([t["tag_id"] for t in plan.filtered_tags(tags, None, LX, "PG")], [2, 3])
            for p, also, keeps in ((None, [], []), ({"groups": {"scene:Graphic Violence": "filter"}, "rule": 2}, ["1 of Graphic Violence"], []),
                                   ({"groups": {"scene:Graphic Violence": "keep"}}, [], ["2 of Graphic Violence"]),
                                   ({"tags": {"1": "filter", "2": "keep", "3": "filter"}}, ["1 of Graphic Violence"], ["1 of Graphic Violence"])):
                self.assertEqual(plan.custom(tags, p, LX, "PG"), {"also": also, "keeps": keeps}, p)

    def test_a_plan_from_before_has_only_what_he_moved_in_it(self):
        """The page used to send every row. Pulp Fiction's and Drive's saved plans were read that day: every
        row of both stands where its level put it."""
        tags = [_said(t, "d*mn") if t["tag_id"] == 4 else t for t in TAGS]
        old = {"groups": {r["key"]: plan.default_for(plan._of_key(r["key"]), LX, "PG") for r in plan.summary(tags, "PG", LX)}, "tags": {}}
        self.assertEqual(plan.by_hand(old, LX, "PG"), {"groups": {}, "tags": {}, "rule": plan.RULE})
        self.assertEqual(plan.action_for(old, tags[3], LX, "PG"), "keep", "the row was on, and he had not touched it")
        moved = {"groups": dict(old["groups"], **{"scene:Kissing": "filter", "word:damn": "keep", "x": "mute"}), "tags": {"9": "keep"}}
        kept = plan.by_hand(moved, LX, "PG")
        self.assertEqual((kept["groups"], kept["tags"]), ({"scene:Kissing": "filter", "word:damn": "keep", "x": "mute"}, {"9": "keep"}))
        self.assertEqual(plan.by_hand(kept, LX, "PG-13"), kept, "a plan of the new kind is what it says")
        self.assertIsNone(plan.by_hand(None, LX, "PG"))

    def test_every_row_of_the_page_can_be_told_from_its_key(self):
        tags = TAGS + [_tag(20, "violence", 13), dict(_tag(21, "nudity", 40, "Sex"), type="audio"), _tag(22, "nudity", 25, "Sex"),
                       _tag(23, "nudity", 36, "Sex"), _tag(24, "nudity", 46, "Nudity & Immodesty"), _tag(25, "language", 5, "Childish Language")]
        for tier in ("G", "PG", "PG-13"):
            for t in tags:
                g = plan.group_of(t)
                if g is not None:
                    self.assertEqual(plan.default_for(plan._of_key(g["key"]), LX, tier), plan.default_for(g, LX, tier), g["key"])

    def test_the_word_heard_has_a_say_where_he_switched_nothing(self):
        """VidAngel wrote "d*mn" and "goddamn" is what is said there."""
        tags = [_said(_tag(4, "language", 60, "Profanity"), "d*mn")]
        for text, p, want in (("goddamn", None, "mute"), ("damn", None, "doesnt_count"), ("goddamn", {"tags": {"4": "keep"}, "rule": 2}, "doesnt_count"),
                              ("goddamn", {"groups": {"word:damn": "keep"}, "rule": 2}, "doesnt_count"), ("damn", {"tags": {"4": "mute"}, "rule": 2}, "mute")):
            m = _card(tags=[4], text=text)
            plan.decide([m], tags, p, LX, "PG")
            self.assertEqual(m["decision"], want, (text, p))


class HeardTests(unittest.TestCase):
    """Violence and talk that VidAngel only mutes, under none of its headings: a row each (2026-12-29)."""

    def tag(self, root, description="", tag_id=1):
        return dict(_tag(tag_id, "violence", 13, root), type="audio", description=description)

    def test_a_row_each_and_each_on_its_shelf(self):
        rows = plan.summary([self.tag(vidangel.HEARD_VIOLENCE), self.tag(vidangel.HEARD_TALK, tag_id=2)], "G", LX)
        self.assertEqual([(g["title"], g["kind"], g["section"], g["root"], g["default"]) for g in rows],
                         [("Violence, sound only", "sound", "Violence", "Violence, sound only", "mute"),
                          ("Other marked talk", "sound", "Other", "Other marked talk", "mute")])
        for g in rows:
            self.assertEqual(plan._of_key(g["key"])["root"], g["root"], "a saved key finds its row")

    def test_a_threat_is_on_at_g_alone_and_only_where_it_is_a_hard_one(self):
        def at(root, said):
            t = self.tag(root, said)
            return "".join("k" if plan.starts(t, plan.group_of(t), LX, l) == "keep" else "F" for l in ("G", "PG", "PG-13"))
        for said, want in (("One man says he will kill another.", "Fkk"), ("Somebody is shot out of sight.", "Fkk"),
                           ("A witness speaks of a murder.", "Fkk"), ("She tells them to hang him.", "Fkk"),
                           ("Somebody is heard being whipped.", "Fkk"), ("One boy threatens another.", "kkk"), ("A gun goes off somewhere.", "kkk"),
                           ("Somebody shouts in the next room.", "kkk"), ("", "Fkk")):
            self.assertEqual(at(vidangel.HEARD_VIOLENCE, said), want, said)
        for said in ("Two people speak of a suicide.", "Somebody makes a joke about a toilet.", ""):
            self.assertEqual(at(vidangel.HEARD_TALK, said), "Fkk", said)
        self.assertEqual(at(vidangel.HEARD_TALK, "Somebody mentions condoms."), "FFk")


def _seen(tag_id, leaf, description="", start=600):
    return {"tag_id": tag_id, "leaf_id": leaf, "leaf": "", "root": "", "mapped_to": "language",
            "type": "audiovisual", "seen": True, "start": start, "end": start, "description": description}


class SeenTests(unittest.TestCase):
    """A swear word that is in the picture: the row, the level and the switch of the same word said."""

    def test_it_is_on_the_row_of_its_word(self):
        for leaf, wrote, key in ((74, "f-word", "word:fuck"), (76, "sh*t", "word:shit"), (66, "*ss", "word:ass"),
                                 (68, "b*tch", "word:bitch"), (73, "d*mn", "word:damn"), (75, "h*ll", "word:hell"),
                                 (77, "God", "word:damn"), (77, "p*ss*ng", "word:piss"), (77, "pr*ck", "word:dick"),
                                 (77, "d*ck", "words:Sexual Reference"), (77, "p*ssy", "words:Sexual Reference"),
                                 (77, "kr*ut", "words:Racial & Bigoted Slurs"), (77, "b*lls", "words:Childish Language"),
                                 (65, "*rse", "words:Profanity"), (67, "b*st*rd", "words:Profanity"),
                                 (77, "Somebody reads an insult.", "words:Profanity"),
                                 # nothing written of it: the leaf says the word
                                 (74, "", "word:fuck"), (69, "", "words:Profanity"), (77, "", "words:Profanity")):
            g = plan.group_of(_seen(1, leaf, wrote))
            self.assertEqual((g["key"], g["kind"]), (key, "word"), (leaf, wrote))
            self.assertIn(plan._of_key(key)["kinds"], (g["kinds"],))

    def test_one_that_is_said_without_a_heading_is_on_that_row_too(self):
        t = dict(_seen(1, 75, "h*ll"), type="audio")
        del t["seen"]
        self.assertEqual(plan.group_of(t)["key"], "word:hell")
        self.assertEqual(plan.summary([t], "PG", LX)[0]["seen"], 0)

    def test_one_switch_covers_said_and_seen_and_the_row_counts_the_seen(self):
        rows = plan.summary([_seen(2, 74, "f-word", 30), _tag(1, "language", 61, "Profanity")], "PG", LX)
        self.assertEqual([(g["key"], g["count"], g["seen"], g["root"]) for g in rows], [("word:fuck", 2, 1, "Profanity")])
        self.assertEqual([t.get("seen") for t in rows[0]["tags"]], [True, None])
        both = dict(_tag(3, "language", 90, "Sexual Reference"), seen=True, said=True)
        row, = plan.summary([both], "PG", LX)
        self.assertEqual((row["key"], row["seen"], row["tags"][0]["said"]), ("words:Sexual Reference", 1, True))

    def test_it_starts_where_the_word_starts_when_it_is_said(self):
        for leaf, wrote, at in ((74, "f-word", "mute mute mute"), (74, "", "mute mute mute"),
                                (76, "sh*t", "mute mute keep"), (76, "", "mute mute keep"), (71, "", "mute mute mute"),
                                (73, "d*mn", "mute keep keep"), (77, "God", "mute mute keep"),
                                (77, "p*ss", "mute keep keep"), (67, "b*st*rd", "mute mute keep")):
            t = _seen(1, leaf, wrote)
            self.assertEqual(" ".join(plan.starts(t, plan.group_of(t), LX, l) for l in ("G", "PG", "PG-13")), at,
                             (leaf, wrote))

    def test_a_symbol_is_left_in_at_every_level_until_somebody_switches_it(self):
        """A flag of its time is no swear word: a film rated G shows it (2026-12-29). The other writing of its row starts on."""
        flag = dict(_tag(1, "language", 101, "Racial & Bigoted Slurs"), seen=True, symbol=True, description="A flag with a swastika.")
        sign = dict(_tag(2, "language", 101, "Racial & Bigoted Slurs"), seen=True, description="A sign has a slur on it.")
        for level in ("G", "PG", "PG-13"):
            self.assertEqual([plan.starts(t, plan.group_of(t), LX, level) for t in (flag, sign)], ["keep", "mute"], level)
            self.assertEqual([t["tag_id"] for t in plan.filtered_tags([flag, sign], None, LX, level)], [sign["tag_id"]])
        his = {"groups": {}, "tags": {str(flag["tag_id"]): "mute"}, "rule": plan.RULE}
        self.assertEqual(len(plan.filtered_tags([flag, sign], his, LX, "PG")), 2)
        self.assertEqual([t.get("symbol") for t in plan.summary([flag, sign], "PG", LX)[0]["tags"]], [True, None], "the page tells them apart")

    def test_only_the_ones_that_are_on_go_to_the_picture(self):
        """filtered_tags: what is covered is made from it, so one that is off must not be in it."""
        tags = [_seen(1, 74, "f-word"), _seen(2, 73, "d*mn"), _tag(3, "language", 62, "Profanity")]
        self.assertEqual([t["tag_id"] for t in plan.filtered_tags(tags, {}, LX, "PG")], [1, 3])
        his = {"groups": {"word:fuck": "keep"}, "tags": {"2": "mute"}, "rule": plan.RULE}
        self.assertEqual([t["tag_id"] for t in plan.filtered_tags(tags, his, LX, "PG")], [2, 3])

    def test_nothing_is_muted_for_one_that_is_only_seen(self):
        both = dict(_tag(3, "language", 90, "Sexual Reference"), seen=True, said=True)
        self.assertEqual([t["tag_id"] for t in slotfit.word_tags([_seen(1, 74, "f-word"), _tag(2, "language", 61), both])], [2, 3])

    def test_what_covers_it_follows_its_switch(self):
        card = _card("seen", ["1"], suggested_decision="blackout")
        got = plan.decide([card], [_seen("1", 74, "f-word")], {}, LX, "PG-13")
        self.assertEqual((card["decision"], got["seen"], got["blackout"]), ("blackout", 1, 0))
        self.assertEqual(plan.describe(got), "1 covered in the picture")
        plan.decide([card], [_seen("1", 74, "f-word")], {"groups": {"word:fuck": "keep"}, "rule": 2}, LX, "PG-13")
        self.assertEqual(card["decision"], "doesnt_count")
        bare = _card("seen", ["1"], suggested_decision=None)
        plan.decide([bare], [_seen("1", 74, "f-word")], {}, LX, "PG-13")
        self.assertEqual(bare["decision"], "blackout", "a word in the picture takes nothing from the sound")

    def test_a_box_that_goes_with_it_follows_the_switch_too(self):
        card = _card("seen", ["1"], suggested_decision="box")
        got = plan.decide([card], [_seen("1", 74, "f-word")], {}, LX, "PG-13")
        self.assertEqual((card["decision"], got["seen"], plan.describe(got)), ("box", 1, "1 covered in the picture"))
        plan.decide([card], [_seen("1", 74, "f-word")], {"groups": {"word:fuck": "keep"}, "rule": 2}, LX, "PG-13")
        self.assertEqual(card["decision"], "doesnt_count")

    def test_one_that_is_said_as_well_has_two_cards_under_one_switch(self):
        both = [dict(_tag("3", "language", 90, "Sexual Reference"), seen=True, said=True)]
        for his, want in (({}, ["mute", "blackout"]), ({"tags": {"3": "keep"}, "rule": plan.RULE}, ["doesnt_count"] * 2)):
            for order in (1, -1):
                cards = [_card("language", ["3"]), _card("seen", ["3"], suggested_decision="blackout")]
                got = plan.decide(cards[::order], both, his, LX, "PG")
                self.assertEqual([c["decision"] for c in cards], want)
                self.assertEqual((got["decided"], got["left"]), (2, 0))


class SpelledTests(unittest.TestCase):
    """A word our lists do not mute by themselves, spelled by a mark: it starts at its own level."""

    def test_it_starts_by_the_word_and_not_by_the_heading(self):
        for wrote, root, at in (("scr*w", "Profanity", "mute keep keep"), ("bl**dy", "Profanity", "mute keep keep"),
                                ("l*rd", "Blasphemy", "mute mute keep"), ("n*ppl*s", "Childish Language", "mute mute keep"),
                                ("sh*t *p", "Childish Language", "mute keep keep"),
                                ("redneck", "Childish Language", "mute mute mute"),
                                ("***", "Profanity", "mute mute mute")):
            t = dict(_tag(1, "language", 999, root), description=wrote)
            g = plan.group_of(t)
            self.assertEqual(" ".join(plan.starts(t, g, LX, l) for l in ("G", "PG", "PG-13")), at, (wrote, g["key"]))

    def test_a_marked_slur_that_is_read_as_a_milder_word_stays_muted(self):
        """Read as a body word it would be kept at PG-13. The film goes by the same answer as the page
        (vidalign.unheard_rows)."""
        for wrote, root, at in (("n*ppl*", "Racial & Bigoted Slurs", "mute mute mute"),
                                ("n*ppl*", "Childish Language", "mute mute keep"),
                                ("redneck", "Racial & Bigoted Slurs", "mute mute mute")):
            t = dict(_tag(1, "language", 999, root), description=wrote)
            g = plan.group_of(t)
            row = {"kinds": None, "family": slotfit.FAMILIES.get(root), "written": slotfit.meaning(wrote)[1]}
            self.assertEqual(" ".join(plan.starts(t, g, LX, l) for l in ("G", "PG", "PG-13")), at, (wrote, root))
            self.assertEqual(" ".join("mute" if plan.vidalign._would_mute(plan.vidalign._means(row, LX), LX, l) else "keep"
                                      for l in ("G", "PG", "PG-13")), at, ("the film", wrote, root))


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


LEVELS = ("G", "PG", "PG-13")


def _as(level):
    """A plan in which every setting was moved by hand to where `level` has it without Trust."""
    return {"groups": {}, "tags": {}, "rule": plan.RULE,
            "set": dict({k: bool(plan.started(k, False)[level]) for k in plan.SETTINGS}, wording=level, trust=False)}


def _put(rule=None, **own):
    return {"groups": {}, "tags": {}, "set": own, "rule": rule or plan.RULE}


def _heard(tag_id, root, said):
    return dict(_said(_tag(tag_id, "violence", 13, root), said), type="audio")


# One entry or more under every setting, and some that no level treats differently. Our own sentences.
MARKED = [_said(_tag(n, *row[:3]), row[3]) for n, row in enumerate((
    ("language", 60, "Profanity", "d*mn"), ("language", 81, "Blasphemy", "G*d"), ("language", 60, "Profanity", "g*dd*mn"),
    ("language", 62, "Profanity", "th* h*ll"), ("language", 999, "Childish Language", "d*rk"), ("language", 999, "Childish Language", ""),
    ("language", 999, "Profanity", "b*st*rd"), ("language", 999, "Sexual Reference", ""), ("language", 61, "Profanity", ""),
    ("nudity", 13, "Kissing", ""), ("nudity", 13, "Kissing", "Two naked people kiss."), ("nudity", 46, "Nudity & Immodesty", "A woman wears a low-cut dress."),
    ("nudity", 42, "Nudity & Immodesty", "A nude woman walks through a garden."), ("violence", 14, "Non-graphic Violence", "A man punches a guard."),
    ("violence", 15, "Graphic Violence", ""), ("nudity", 46, "Sex", "")), 100)] + [
    _heard(200, vidangel.HEARD_VIOLENCE, "One man says he will kill another."), _heard(201, vidangel.HEARD_VIOLENCE, "A gun goes off somewhere."),
    _heard(202, vidangel.HEARD_TALK, "Somebody mentions condoms."), _heard(203, vidangel.HEARD_TALK, "Two people speak of a suicide.")] + [
    _said(_tag(n, "violence", *row[:2]), row[2]) for n, row in enumerate((
        (14, "Non-graphic Violence", "A guard is tortured on a rack."), (21, "Gore", ""), (20, "Drugs & Alcohol", "Two men smoke."),
        (19, "Medical & Body Process", "A nurse gives a boy a shot.")), 300)] + [
    dict(_said(_tag(400, "violence", 17), "Two men argue in a car."), type="audiovisual"),
    _said(_tag(401, "nudity", 36, "Sex"), "A man ogles a woman."), _said(_tag(402, "nudity", 37, "Sex"), "A man and a woman kiss in bed."),
    _said(_tag(403, "nudity", 41, "Nudity & Immodesty"), "A man takes a shower. He is seen from the waist up.")]


class SettingsTests(unittest.TestCase):
    """Everything a level changes is a setting under it (user-dictated 2026-12-29)."""

    def done(self, p, level):
        """What is decided for every entry above, for every listed word nobody marked, and for one that stands on an entry."""
        cards = [_card(text=w) for w in sorted(LX.index)] + [_card(text="", label=c, severity=n) for c in lexicon.TIERS["G"] for n in range(6)] \
            + [_card(tags=[t["tag_id"]], text=w) for t in MARKED if t["mapped_to"] == "language" for w in ("", "damn", "god", "ass", "goddamn", "shit", "bastard")]
        plan.decide(cards, MARKED, p, LX, level)
        return [plan.action_for(p, t, LX, level) for t in MARKED], [c["decision"] for c in cards]

    def test_a_level_is_nothing_but_its_settings(self):
        """One level with every setting moved to where another has it decides everything as that one does. On Trust the
        level itself is the measure, so this is asked without; and Off by hand is off for what is on the floor, too."""
        own = {l: self.done(_put(trust=False, **({"violence": False} if l == "PG-13" else {})), l) for l in LEVELS}
        self.assertEqual(len({str(v) for v in own.values()}), 3)
        for a in LEVELS:
            for b in LEVELS:
                self.assertEqual(self.done(_as(b), a), own[b], "%s set as %s" % (a, b))

    def test_every_entry_the_levels_treat_differently_has_a_setting(self):
        """plan.unnamed over what each heading can be graded as is asked of VidAngel's own lists, which are not here."""
        keys = [plan.setting_of(t, LX) for t in MARKED]
        self.assertEqual(set(keys) - {None}, set(plan.SETTINGS) - {"silly", "shots"})
        for t, key in zip(MARKED, keys):
            at = {plan.action_for(None, t, LX, l) for l in LEVELS}
            if key not in plan._WEIGHED.values() and key not in plan.bodies.KINDS:
                self.assertEqual(key is None, len(at) == 1, t)
            self.assertIsNone(plan.unnamed(t, LX))
        with mock.patch.object(plan, "unjudged", side_effect=lambda t, g, lx, tier: tier == "G"):
            self.assertEqual(plan.unnamed(_tag(1, "nudity", 46, "Costumes"), LX), ("Costumes", ("G",)))
            self.assertIsNone(plan.unnamed(_tag(1, "violence", 20, "Drugs & Alcohol"), LX))
        self.assertIsNone(plan.setting_of({"mapped_to": "unmapped", "root": "Credits & Extras"}))

    def test_a_locked_scene_is_moved_by_nothing(self):
        """Decided 2026-12-30: the page shows it greyed out, so no plan, level or toggle may say otherwise."""
        shut = [dict(_tag(1, "nudity", 46, "Nudity & Immodesty"), description="A teenage girl wears a short skirt."), dict(_tag(2, "nudity", 40, "Sex"), description="A man rapes a woman.")]
        free = [dict(_tag(3, "nudity", 46, "Nudity & Immodesty"), description="A woman wears a short skirt."), dict(_tag(4, "nudity", 37, "Sex"), description="A young couple kiss in bed.")]
        for t in shut + free:
            g = plan.group_of(t)
            self.assertEqual(plan.locked(t, g), t in shut, t)
            shown = [{"rule": plan.RULE, "groups": {}, "tags": {str(t["tag_id"]): "keep"}}, {"rule": plan.RULE, "groups": {g["key"]: "keep"}, "tags": {}},
                     {"rule": plan.RULE, "groups": {}, "tags": {}, "set": {k: False for k in plan.SETTINGS}}, {"rule": plan.RULE, "groups": {g["key"]: "keep"}, "tags": {}, "set": {"trust": False}}]
            for level in LEVELS:
                for p in shown:
                    self.assertEqual(plan.action_for(p, t, LX, level), "filter" if t in shut else "keep", (t, level, p))
        rows = {r["key"]: r for r in plan.summary(shut + free, "PG-13", LX)}
        self.assertEqual([(t["id"], t.get("locked", False)) for r in rows.values() for t in r["tags"] if t.get("locked")], [("1", True), ("2", True)])
        self.assertFalse(any(t.get("open") or t.get("judged") for r in rows.values() for t in r["tags"] if t.get("locked")))
        self.assertEqual([r["locked"] for r in plan.summary(shut[:1], "PG-13", LX)], [True])
        self.assertFalse(plan.locked({"tag_id": 5, "root": "Profanity", "mapped_to": "language", "description": "a teenage girl"}, {"kind": "word", "key": "word:x"}))

    def test_a_setting_moves_its_own_entries_and_no_others(self):
        for level in LEVELS:
            before = [plan.action_for(None, t, LX, level) for t in MARKED]
            for key in plan.SETTINGS:
                for own in (True, False):
                    after = [plan.action_for(_put(**{key: own}), t, LX, level) for t in MARKED]
                    for t, was, now in zip(MARKED, before, after):
                        self.assertEqual(now != "keep", own if plan.setting_of(t, LX) == key else was != "keep", (level, key, own, t))

    def test_what_he_switched_in_the_list_is_stronger_than_a_setting(self):
        kiss, word = MARKED[9], MARKED[0]
        off, on = {"kissing": False, "mild": False}, {"kissing": True, "mild": True}
        for p, want in (({"set": on}, ("filter", "mute")), ({"set": off}, ("keep", "keep")),
                        ({"set": on, "groups": {"scene:Kissing": "keep", "word:damn": "keep"}}, ("keep", "keep")),
                        ({"set": off, "groups": {"scene:Kissing": "filter", "word:damn": "mute"}}, ("filter", "mute")),
                        ({"set": on, "groups": {"scene:Kissing": "filter"}, "tags": {"109": "keep", "100": "keep"}}, ("keep", "keep"))):
            for level in LEVELS:
                self.assertEqual(tuple(plan.action_for(dict(p, rule=2), t, LX, level) for t in (kiss, word)), want, (p, level))

    def test_a_word_nobody_marked_goes_by_its_setting_and_its_row_is_stronger(self):
        def does(p, level):
            cards = [_card(text=w) for w in ("damn", "god", "goddamn", "shit")]
            plan.decide(cards, [], p, LX, level)
            return "".join(c["decision"][0] for c in cards).replace("d", "k")
        self.assertEqual([does(None, l) for l in LEVELS], ["mmmm", "kmmm", "kkmk"])
        self.assertEqual(does({"set": {"mild": True}, "rule": 2}, "PG"), "mmmm")
        self.assertEqual(does({"set": {"god": False}, "rule": 2}, "PG"), "kkmm")
        self.assertEqual(does({"set": {"god": False, "strong": False, "mild": False}, "rule": 2}, "G"), "kkmk", "what goes at every level is in none of them")
        self.assertEqual(does({"groups": {"word:shit": "keep"}, "set": {"mild": True}, "rule": 2}, "PG"), "mmmk")

    def test_a_childish_word_goes_with_the_entry_it_stands_on(self):
        """A word list has no such heading: heard under one of its entries the word is that one's."""
        for own, level, want in (({"childish": False}, "G", "doesnt_count"), ({"childish": True}, "PG", "mute"),
                                 ({"mild": True}, "PG", "doesnt_count"), ({"mild": False}, "G", "mute")):
            m = _card(tags=[104], text="ass")
            plan.decide([m], MARKED, {"set": own, "rule": 2}, LX, level)
            self.assertEqual(m["decision"], want, (own, level))

    def test_silly_words_and_the_wording_stand_where_the_level_has_them(self):
        for nothing in (None, {}, "not a plan", {"set": None}, {"set": {}}, {"set": {"silly": "yes", "wording": "R"}}):
            self.assertEqual([(plan.silly(nothing, l), plan.wording(nothing, l)) for l in LEVELS], [(True, "G"), (False, "PG"), (False, "PG-13")], nothing)
        for own in (True, False):
            self.assertEqual([plan.silly({"set": {"silly": own}}, l) for l in LEVELS], [own] * 3)
        self.assertEqual([plan.wording({"set": {"wording": "PG"}}, l) for l in LEVELS], ["PG"] * 3)

    def test_a_shot_stays_one_or_is_another_sound(self):
        """On a rating, until each scene has an answer of its own, it is the soft one."""
        self.assertEqual(plan.SETTINGS["shots"], ((True, plan.TRUST, plan.TRUST), "Gunshots"))
        for rating in plan.RATED:
            self.assertEqual([plan.no_shots({"set": {"shots": rating}}, l) for l in LEVELS], [False] * 3, rating)
        self.assertEqual([plan.no_shots({"set": {"shots": plan.TRUST}}, l) for l in LEVELS], [True, False, False], "saved before there were two")
        for nothing in (None, {}, {"set": {"shots": "no"}}):
            self.assertEqual([plan.no_shots(nothing, l) for l in LEVELS + (None,)], [True, False, False, False], nothing)
        for own in (True, False):
            self.assertEqual([plan.no_shots({"set": {"shots": own}}, l) for l in LEVELS], [own] * 3)
        self.assertEqual(plan.normalize({"set": {"shots": True}})["set"], {"shots": True})

    def test_the_gunshots_are_a_choice_only_where_a_violent_scene_is_black(self):
        def has(root, says="Something happens.", kind="audiovisual", cat="violence"):
            return plan.has_violent_scene([{"tag_id": "1", "type": kind, "root": root, "leaf": root, "leaf_id": "15", "mapped_to": cat, "description": says}])
        self.assertEqual([has("Graphic Violence"), has("Non-graphic Violence")], [True, True], "no shot in the sentence is no \"no\"")
        self.assertEqual([has("Medical & Body Process"), has("Drugs & Alcohol"), has("Kissing", cat="nudity"), has("Graphic Violence", kind="audio")], [False] * 4)
        self.assertEqual([plan.has_violent_scene(x) for x in (None, [], [{}])], [False] * 3)

    def test_a_stored_plan_keeps_settings_and_nothing_else_in_their_place(self):
        kept = {"kissing": True, "silly": False, "wording": "PG-13"}
        self.assertEqual(plan.normalize({"set": dict(kept, kisses=True, god="on", mild=1, talk=None)})["set"], kept)
        for no in (None, 1, [], {}, {"wording": True}, {"wording": "R"}, {"silly": "G"}, {"silly": "trust"}, {"trust": True}, {"trust": "trust"}):
            self.assertNotIn("set", plan.normalize({"set": no}))
        for raw in ({"groups": {}, "tags": {}, "set": kept}, {"groups": {}, "tags": {}, "set": kept, "rule": 2}):
            self.assertEqual(plan.by_hand(raw, LX, "PG")["set"], kept, "an older plan too")

    def test_a_picked_level_takes_every_switch_back_and_no_single_entry(self):
        kept = {"groups": {"word:hell": "keep", "scene:Sex": "PG"}, "tags": {"3": "mute"}, "rule": 2}
        self.assertEqual(plan.leveled(dict(kept, set={"mild": True, "silly": True, "wording": "G", "gore": "PG", "trust": False})), dict(kept, groups={}))
        self.assertEqual((plan.leveled(kept), plan.leveled(None)), (dict(kept, groups={}), None))

    def test_the_page_is_told_which_setting_an_entry_stands_under(self):
        rows = {t["id"]: (t["set"], t["default"]) for g in plan.summary(MARKED, "PG", LX) for t in g["tags"]}
        self.assertEqual((rows["109"], rows["110"]), (("kissing", "keep"), (None, "filter")))

    def test_the_map_says_of_which_words_anything_is_muted(self):
        def of(p, level):
            return plan.mutes(MARKED, p, LX, level)
        self.assertEqual([of(None, l) for l in LEVELS], [None] * 3, "the level's own is not said")
        for a in LEVELS:
            for b in LEVELS:
                own, there = ([k for k in plan.OF_WORDS if plan.started(k)[l]] for l in (b, a))
                self.assertEqual(of(_as(b), a), None if own == there else own, (a, b))
        self.assertIsNone(of(_put(mild="trust", god="trust"), "PG"), "on Trust a word goes by the level's own table")
        self.assertEqual(of({"tags": {"100": "mute"}, "rule": 2}, "PG-13"), ["mild"], "one entry of it is enough")
        self.assertEqual(of({"groups": {"word:bastard": "mute", "words:Childish Language": "mute"}, "rule": 2}, "PG"), ["strong", "god", "childish"])
        self.assertIsNone(of({"groups": {"words:Profanity": "keep"}, "rule": 2}, "PG"), "a row switched off leaves the setting on: in doubt it is named")
        self.assertEqual(plan.mutes([], {"set": {"strong": False}, "rule": 2}, LX, "PG"), ["god"], "heard words have no entry")

    def test_the_name_says_each_moved_setting_once(self):
        def name(own, level="PG", **more):
            return plan.custom(MARKED, dict({"set": own, "rule": 2}, **more), LX, level)
        self.assertEqual(name({"kissing": True, "silly": True, "wording": "G"}),
                         {"also": ["kissing"], "keeps": [], "told": ["silly words", "gentle wording"]})
        self.assertEqual(name({"mild": False, "god": False, "silly": False}, "G"),
                         {"also": [], "keeps": ["mild swear words", "God's name"], "told": ["plain words"]})
        self.assertEqual(name({"kissing": False, "strong": True, "silly": False, "wording": "PG"}), {"also": [], "keeps": []}, "where the level has it")
        self.assertEqual(name({"shots": True, "wording": "G"})["told"], ["gentle wording", "no gunshots"])
        self.assertEqual(name({"shots": False}, "G")["told"], ["soft gunshots"])
        self.assertEqual(name({"kissing": True}, tags={"109": "keep"}), {"also": ["kissing"], "keeps": ["1 of Kissing"]})
        self.assertEqual(name({"kissing": True}, groups={"scene:Kissing": "filter"}), {"also": ["kissing"], "keeps": []})
        self.assertEqual(plan.custom([], {"set": {"kissing": True, "mild": True}, "rule": 2}, LX, "PG"), {"also": ["mild swear words"], "keeps": []},
                         "a film without a kiss has nothing under it; a swear word can be heard in any")


class TrustTests(unittest.TestCase):
    """Off, the two ratings and On (user-dictated 2026-12-30 and 2026-12-31)."""
    FIVE = ("nudity", "sex", "suggestive", "violence", "graphic", "drugs", "medical")      # and the gunshots, which are no entry in a list

    def of(self, p, level, key):
        return "".join("k" if plan.action_for(p, t, LX, level) == "keep" else "F" for t in MARKED if plan.setting_of(t, LX) == key)

    def all(self, p, level):
        return [plan.action_for(p, t, LX, level) for t in MARKED]

    def test_which_start_on_the_levels_rating_and_never_at_g(self):
        self.assertEqual([k for k in plan.SETTINGS if set(plan.RATED) & set(plan.started(k).values())], list(self.FIVE) + ["shots"])
        self.assertEqual(plan.started("nudity"), {"G": True, "PG": "PG", "PG-13": "PG-13"})
        self.assertEqual({plan.started(k)["G"] for k in plan.SETTINGS}, {True})
        self.assertEqual([k for k in plan.SETTINGS if k not in plan.TRUSTED], ["silly"])

    def test_on_is_all_off_is_none_and_trust_is_what_the_judge_says(self):
        for key in set(plan.TRUSTED) - {"shots"}:
            for level in LEVELS:
                on, off, trust = (self.of(_put(**{key: v}), level, key) for v in (True, False, plan.TRUST))
                self.assertEqual((set(on), set(off)), ({"F"}, {"k"}), (key, level))
                self.assertEqual(trust, "".join("F" if plan.judged(t, plan.group_of(t), LX, level) else "k" for t in MARKED if plan.setting_of(t, LX) == key), (key, level))

    def test_a_grade_is_measured_against_the_rating_and_doubt_is_filtered(self):
        cut, kiss, bare = _said(_tag(1, "violence", 15, "Graphic Violence"), "x"), _said(_tag(2, "nudity", 13, "Kissing"), "x"), _said(_tag(3, "nudity", 46, "Nudity & Immodesty"), "x")
        for grade, want in (("G", "kk"), ("PG", "kk"), ("PG-13", "kF"), ("R", "FF")):
            with mock.patch.object(plan, "_graded", return_value=grade):
                for t in (cut, kiss, bare):
                    key = plan.group_of(t)["key"]
                    for l in LEVELS:
                        does = [plan.action_for({"groups": {key: r}, "tags": {}}, t, LX, l) for r in plan.RATED]
                        self.assertEqual("".join("k" if d == "keep" else "F" for d in does), want, (grade, t["root"], l, "whatever the film's level is"))
        fight = _said(_tag(4, "violence", 14, "Non-graphic Violence"), "")
        with mock.patch.object(plan, "_graded", return_value=None):
            for t in (cut, kiss, bare, fight):
                self.assertEqual([plan.judged(t, plan.group_of(t), LX, l) for l in LEVELS], [True] * 3, t["root"])
            self.assertEqual([plan.action_for(p, fight, LX, "PG-13") for p in (None, _put(trust=False))], ["filter", "keep"])

    def test_what_was_saved_while_there_was_one_goes_by_the_films_level(self):
        old = {"groups": {"scene:Sex": "trust", "word:damn": "keep"}, "tags": {"3": "mute"}, "set": {"gore": "trust", "trust": False}, "rule": 3}
        self.assertEqual(plan.normalize(old), old)
        for level in plan.RATED:
            self.assertEqual(plan.by_hand(old, LX, level), dict(old, groups={"scene:Sex": level, "word:damn": "keep"}, set={"gore": level, "trust": False}))
            for t in MARKED:
                self.assertEqual(plan.action_for(old, t, LX, level), plan.action_for(plan.by_hand(old, LX, level), t, LX, level))
        self.assertEqual(plan.by_hand(old, LX, "G"), dict(old, groups={"word:damn": "keep"}, set={"trust": False}), "G is no rating: all of it goes, as G has it")
        new = dict(old, groups={"scene:Sex": "PG"}, set={"gore": "PG-13"})
        self.assertEqual([plan.by_hand(plan.normalize(new), LX, l) for l in LEVELS], [new] * 3, "and what is saved now stays what it is")

    def test_a_black_screen_is_measured_by_the_strictest_rating_in_it(self):
        blood, bed = _said(_tag(1, "violence", 15, "Graphic Violence"), "A man bleeds."), _said(_tag(2, "nudity", 38, "Sex"), "Two people lie in bed.")
        self.assertEqual([plan.level_of(None, [blood, bed], LX, l) for l in LEVELS], list(LEVELS), "the film's own where nobody moved anything")
        for p, want in ((_put(graphic="PG"), "G PG PG"), (_put(graphic="PG-13"), "G PG PG-13"), (_put(graphic="PG-13", sex="PG-13"), "PG-13 PG-13 PG-13"), (_put(graphic=True), "G PG PG-13")):
            self.assertEqual([plan.level_of(p, [blood, bed], LX, l) for l in LEVELS], want.split(), p)
        a, b = {"vidangel": {"tags": [1]}}, {"vidangel": {"tags": ["2", "77"]}}
        plan.measure([a, b, {}], [blood, bed], _put(graphic="PG"), LX, "PG-13")
        self.assertEqual((a.get("level"), b.get("level")), ("PG", None))

    def test_the_floor_holds_under_trust_whatever_the_judge_says(self):
        """Our own sentences: somebody young, an assault, a naked body, a child that is hurt."""
        for root, leaf, cat, said in (("Kissing", 13, "nudity", "Two naked people kiss."), ("Sex", 40, "nudity", "A man forces himself on a woman."),
                                      ("Nudity & Immodesty", 42, "nudity", "A teenage girl swims in her underwear."), ("Non-graphic Violence", 14, "violence", "A father beats his son with a belt."),
                                      ("Graphic Violence", 15, "violence", "A man is tortured with a knife.")):
            t = _said(_tag(1, cat, leaf, root), said)
            self.assertTrue(plan._on_the_floor(*plan._seen(t)), said)
            with mock.patch.object(plan, "_graded", return_value="G"):
                for level in LEVELS:
                    for p in ({"groups": {plan.group_of(t)["key"]: plan.TRUST}, "tags": {}}, _put(**{k: plan.TRUST for k in plan.TRUSTED})):
                        self.assertEqual(plan.action_for(p, t, LX, level), "filter", (said, level))

    def test_nobody_asks_the_judge_about_what_is_not_on_trust(self):
        with mock.patch.object(plan, "_graded", side_effect=AssertionError("asked")):
            for level in LEVELS:
                self.all(_put(trust=False), level)
                for t in MARKED:
                    if plan.setting_of(t, LX) not in self.FIVE:
                        plan.action_for(None, t, LX, level)
            self.all(None, "G")

    def test_the_toggle_off_is_the_level_without_a_judge(self):
        """Non-graphic violence is on at PG and off at PG-13, but for what is on the floor; the others are on."""
        with mock.patch.object(plan, "_graded", return_value="G"):
            self.assertEqual([self.of(_put(trust=False), l, "violence") for l in LEVELS], ["FF", "FF", "kF"])
            self.assertEqual([self.of(None, l, "violence") for l in LEVELS], ["FF", "kF", "kF"])
            for key in ("graphic", "drugs", "medical"):
                self.assertEqual([self.of(_put(trust=False), l, key) for l in LEVELS], ["F"] * 3, key)
                self.assertEqual([self.of(None, l, key) for l in LEVELS], ["F", "k", "k"], key)
        self.assertEqual([plan.setting(_put(trust=False), l, "shots") for l in LEVELS], [True, False, False])
        self.assertEqual((plan.trusts(None), plan.trusts({}), plan.trusts(_put(trust=False))), (True, True, False))

    def test_an_entry_switched_by_hand_holds_under_every_position(self):
        for t in MARKED:
            own = plan.setting_of(t, LX)
            for v in (True, False, plan.TRUST):
                for a in ("filter" if plan.group_of(t)["kind"] == "scene" else "mute", "keep"):
                    p = dict(_put(**({own: v} if own else {})), groups={plan.group_of(t)["key"]: v if v == plan.TRUST else a}, tags={str(t["tag_id"]): a})
                    self.assertEqual([plan.action_for(p, t, LX, l) for l in LEVELS], [a] * 3, (t, v))

    def test_a_row_can_be_on_trust_and_a_single_entry_cannot(self):
        p = plan.normalize({"groups": {"scene:Gore": "trust", "word:damn": "trust"}, "tags": {"1": "trust", "2": "keep"}})
        self.assertEqual((p["groups"], p["tags"]), ({"scene:Gore": "trust", "word:damn": "trust"}, {"2": "keep"}))
        gore = next(t for t in MARKED if t["root"] == "Gore")
        with mock.patch.object(plan, "_graded", return_value="PG-13"), mock.patch.object(plan, "_on_the_floor", return_value=False):
            self.assertEqual([plan.action_for(p, gore, LX, l) for l in LEVELS], ["filter", "filter", "keep"])
        self.assertEqual([plan.action_for(dict(p, set={"mild": True}), MARKED[0], LX, l) for l in LEVELS], ["mute", "keep", "keep"], "a word goes by the level's own table")
        cards = [_card(text="damn")]
        plan.decide(cards, [], dict(p, set={"mild": True}), LX, "PG")
        self.assertEqual(cards[0]["decision"], "doesnt_count", "and so does one that nobody marked")

    def test_a_plan_saved_before_there_was_trust_reads_as_it_did(self):
        """Switched off, its non-graphic violence left filtered what is too much for every level."""
        old = _put(rule=2, violence=False)
        for level in LEVELS:
            self.assertEqual(self.of(old, level, "violence"), "kF", level)
            new = plan.renewed(old, MARKED, LX, level)
            self.assertEqual((self.all(new, level), new["rule"]), (self.all(old, level), plan.RULE), level)
            self.assertEqual(new["tags"], {"300": "filter"}, "that one has a switch of its own now")
            self.assertEqual((plan.saved(old, LX, level)["rule"], plan.saved(new, LX, level)["rule"]), (2, plan.RULE))
        self.assertIs(plan.renewed(new, MARKED, LX, "PG"), new)
        self.assertEqual(old["tags"], {}, "the old one is not written over")

    def test_the_page_is_told_which_scenes_are_not_decided_yet_and_why_the_others_were(self):
        """Open is what a reading answers for and no hard rule has settled (2026-12-30)."""
        rows = lambda tags: {t["id"]: t for g in plan.summary(tags, "PG", LX) for t in g["tags"]}
        asked = {str(t["tag_id"]) for t in MARKED if plan.read_for(plan.group_of(t))}
        hard = {str(t["tag_id"]) for t in MARKED if plan.hard(t, plan.group_of(t))}
        before = rows(MARKED)
        self.assertEqual({k for k, t in before.items() if t.get("open")}, asked - hard)
        self.assertTrue(asked - hard and asked < set(before), "the list here has both")
        self.assertFalse([k for k, t in before.items() if "why" in t])
        after = rows([dict(t, read={"stays": "PG", "why": "A game."}) if str(t["tag_id"]) in asked else t for t in MARKED])
        self.assertEqual(({k for k, t in after.items() if "why" in t}, [k for k, t in after.items() if t.get("open")]), (asked, []))

    def test_the_page_is_told_what_each_rating_does_and_what_is_done_without(self):
        with mock.patch.object(plan, "_graded", return_value="PG"):
            seen = [dict(t, read={"stays": "PG", "why": ""}) if plan.setting_of(t, LX) in plan.bodies.KINDS else t for t in MARKED]     # unseen, a body's entry is a guess
            rows = {l: {t["id"]: t for g in plan.summary(seen, l, LX) for t in g["tags"]} for l in LEVELS}
            for level in LEVELS:
                for t in seen:
                    row, own = rows[level][str(t["tag_id"])], plan.setting_of(t, LX)
                    self.assertEqual(row.get("judged"), level if level != "G" and own in self.FIVE else None)
                    self.assertEqual(row["default"], plan.action_for(None, t, LX, level))
                    self.assertEqual(row.get("plain", row["default"]), plan.action_for(_put(trust=False), t, LX, level))
                    for r in plan.RATED:
                        self.assertEqual(row.get(r, row["default"]), plan.action_for({"groups": {plan.group_of(t)["key"]: r}, "tags": {}}, t, LX, level))
                    self.assertNotIn(row["default"], [row.get(k) for k in plan.RATED + ("plain",)], "only where it is another")

    def test_the_name_says_which_rating_only_where_the_level_did_not_start_it_there(self):
        def told(p, level="PG"):
            got = plan.custom(MARKED, p, LX, level)
            self.assertEqual((got["also"], got["keeps"]), ([], []))
            return got.get("told")
        self.assertEqual((told(None), told(_put(graphic="PG")), told(_put(graphic="PG-13"))), (None, None, ["graphic violence at PG-13"]))
        self.assertEqual((told(_put(trust=False)), told(_put(trust=False), "G")), (["without trust"], None))
        self.assertEqual((told(_put(gore="PG")), told(_put(kissing="PG-13"))), (["gore at PG"], ["kissing at PG-13"]))
        self.assertEqual((told({"groups": {"scene:Sex": "PG"}, "tags": {}}), told({"groups": {"scene:Sex": "PG"}, "tags": {}}, "G")), (None, ["Sex at PG"]))
        five = {k: "PG" for k in self.FIVE + ("shots",)}
        self.assertEqual(told(_put(**five), "G"), ["with trust"], "the toggle, pressed where the level has it off")
        self.assertEqual(told(_put(**dict(five, gore="PG")), "G"), ["with trust", "gore at PG"])
        self.assertEqual(told(_put(graphic="PG-13"), "G"), ["graphic violence at PG-13"])


class NormalizeTests(unittest.TestCase):
    def test_which_rule_a_plan_was_saved_under_is_kept(self):
        self.assertEqual(plan.normalize({"rule": 2})["rule"], 2)
        for junk in ({}, {"rule": "2"}, {"rule": 0}, {"rule": None}):
            self.assertNotIn("rule", plan.normalize(junk))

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
        self.assertIn("2 with no answer", plan.describe(st))

    def test_a_scene_is_never_muted(self):
        cards = [_card("nudity", [7])]
        plan.decide(cards, TAGS, {"groups": {"scene:Sex": "mute"}, "tags": {}}, LX, "PG")
        self.assertEqual(cards[0]["decision"], "blackout+mute")

    def test_a_filtered_scene_takes_the_treatment_its_lines_call_for(self):
        """Decided 2026-12-27: the screen goes black, and whether the sound goes too is read from what is
        said meanwhile, in the film's subtitles. The card already opens with that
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
