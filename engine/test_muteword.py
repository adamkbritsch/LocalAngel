#!/usr/bin/python3
"""What the voices are given for each mute (muteword.py)."""
import copy
import json
import unittest
from unittest import mock

import lexicon
import lineword
import muteword
import slotfit
import spoken

LX = lexicon.Lexicon()
RATE = "24/1"
TIERS = ("PG-13", "PG", "G")


def mute(at, secs, text, n=[0], **more):
    n[0] += 1
    va = dict((k, more.pop(k)) for k in ("slot", "sound_only") if k in more)
    m = dict({"id": "m%03d" % n[0], "start_frame": int(round(at * 24)),
              "end_frame": int(round((at + secs) * 24)), "category": "language",
              "decision": "mute", "text": text, "label": text or "Language"}, **more)
    if va:
        m["vidangel"] = va
    return m


def cue(at, secs, text, track=2):
    return {"start_cs": int(at * 100), "end_cs": int((at + secs) * 100), "text": text,
            "track": track}


def word(at, text, secs=0.3):
    return {"start_cs": int(at * 100), "end_cs": int((at + secs) * 100), "text": text}


def cover(moments, cues, tier="PG", words=(), quiet=()):
    return muteword.cover(moments, cues, list(words), RATE, LX, tier, quiet)


class SillySwitch(unittest.TestCase):
    """Which word it is, how plainly a line says it and which kinds of words are muted may be switched apart from the
    level (plan.silly, plan.wording, describe.words_muted)."""

    def asked(self, **k):
        slots, fit, seen = muteword.lineword.slots, muteword.lineword.fit, []

        def ask(name, real):
            def fn(*a, **more):
                seen.append((name, json.dumps(dict((k, more[k]) for k in ("silly", "wording", "mutes") if k in more))))
                return real(*a, **more)
            return fn
        with mock.patch.object(muteword.lineword, "slots", side_effect=ask("slots", slots)), \
                mock.patch.object(muteword.lineword, "fit", side_effect=ask("fit", fit)):
            muteword.cover([mute(11, .6, "fucking"), mute(40, .5, "shit")],       # and one nobody has the line of
                           [cue(10, 2, "This is not my fucking problem!")], [], RATE, LX, "PG", **k)
        return set(seen)

    def test_everything_that_picks_a_word_is_told(self):
        for said in ({"silly": True}, {"silly": False}, {"wording": "G"}, {"mutes": ["mild"]}, {"mutes": []}):
            self.assertEqual(self.asked(**said), {("slots", json.dumps(said)), ("fit", json.dumps(said))})

    def test_without_it_the_level_has_its_own(self):
        for k in ({}, {"silly": None, "wording": None, "mutes": None}):
            self.assertEqual(self.asked(**k), {("slots", "{}"), ("fit", "{}")})

    def test_a_word_the_edition_mutes_by_hand_stands_for_no_other(self):
        """At PG "chump" stays in the film and may stand for another word; not where it is muted by hand."""
        def says(word, **k):
            rows, _info = muteword.cover([mute(10.6, .6, word)], [cue(10, 2, "That %s took my coat." % word)], [],
                                         RATE, LX, "PG", **k)
            return rows[0]["word"]
        self.assertEqual((says("schmuck"), says("schmuck", mutes=["strong", "god"])), ("chump", "chump"))
        self.assertNotIn(says("schmuck", mutes=["strong", "god", "childish"]), ("chump", "schmuck", ""))
        for k in ({}, {"mutes": ["strong", "god"]}, {"mutes": ["strong", "god", "childish"]}):
            self.assertEqual(says("asshole", **k), "oaf")               # a swear word has one, whatever is muted


class OneWord(unittest.TestCase):
    def test_the_word_and_the_line(self):
        rows, info = cover([mute(11, .6, "fucking")], [cue(10, 2, "This is not my fucking problem!")])
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["word"], r["wide"], r["from"], r["why"]),
                         ("flipping", False, "subtitles", ""))
        self.assertEqual([x["text"] for x in r["lines"]], ["This is not my flipping problem!"])
        self.assertEqual((r["lines"][0]["start_frame"], r["lines"][0]["end_frame"]), (240, 288))
        self.assertEqual((r["start_frame"], r["end_frame"]), (264, 278))
        self.assertEqual(info, {"stretches": 1, "word": 1, "line": 0, "none": 0, "black": 0})

    def test_the_word_is_the_one_the_line_has(self):
        """The two are said in each other's place, so they must never disagree."""
        cues = [cue(10, 3, "What the fuck is this shit doing in my goddamn car?")]
        for tier in TIERS:
            for at, text in ((10.4, "fuck"), (11, "shit"), (12.2, "goddamn")):
                if tier == "PG-13" and text != "fuck":
                    continue
                r = cover([mute(10.4, .4, "fuck"), mute(11, .4, "shit"), mute(12.2, .4, "goddamn")]
                          if tier != "PG-13" else [mute(10.4, .4, "fuck")], cues, tier)[0]
                hit = next(x for x in r if x["start_frame"] == int(round(at * 24)))
                self.assertIn(hit["word"], hit["lines"][0]["text"].replace("\n", " "))

    def test_the_same_line_has_the_same_word_whatever_else_is_muted(self):
        line, other = cue(20, 2, "Where is the fucking money?"), cue(10, 2, "Shut the fuck up!")
        alone = cover([mute(21, .5, "fucking")], [line], "G")[0][0]
        both = cover([mute(10.8, .5, "fuck"), mute(21, .5, "fucking")], [other, line], "G")[0][1]
        self.assertEqual(alone["word"], both["word"])
        self.assertEqual(alone["lines"][0]["text"], both["lines"][0]["text"])

    def test_two_of_one_word_in_a_line_are_told_apart(self):
        cues = [cue(10, 4, "This shit is not the shit I paid for.")]
        rows, _i = cover([mute(10.3, .4, "shit"), mute(12, .4, "shit")], cues, "G")
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["word"] for r in rows], ["shrimp", "shrimp"])
        self.assertEqual(rows[0]["lines"][0]["text"].replace("\n", " "), "This shrimp is not the shrimp I paid for.")
        rows, _i = cover([mute(10.3, .4, "shit"), mute(12, .4, "damn")], [cue(10, 4, "This shit is not the damn boat I paid for.")], "G")
        self.assertEqual([r["word"] for r in rows], ["shrimp", "dagnab"])

    def test_mutes_that_overlap_are_one_and_what_is_between_them_is_said(self):
        rows, _i = cover([mute(10.5, .6, "fuck"), mute(11, .7, "shit")],
                         [cue(10, 2, "You're gonna fuck my shit up.")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]["ids"]), 2)
        self.assertEqual(rows[0]["word"], "flip my crud")

    def test_a_film_without_subtitles_is_read_from_what_was_heard(self):
        heard = [word(10, "Shut"), word(10.3, "the"), word(10.6, "fuck"), word(10.9, "up.")]
        r = cover([mute(10.6, .4, "fuck")], [], words=heard)[0][0]
        self.assertEqual((r["word"], r["from"]), ("flip", "transcript"))
        self.assertEqual([x["text"] for x in r["lines"]], ["Shut the flip up."])

    def test_a_word_nobody_has_the_line_of(self):
        r = cover([mute(10.6, .4, "fuck")], [cue(100, 2, "Hello.")])[0][0]
        self.assertEqual((r["word"], r["lines"], r["wide"]), ("flip", [], False))

    def test_what_a_list_does_not_know_is_not_made_up(self):
        r, info = cover([mute(10.6, .4, "wally")], [cue(10, 2, "Oh wally, no.")])
        self.assertIsNone(r[0]["word"])
        self.assertTrue(r[0]["why"])
        self.assertEqual(info["none"], 1)

    def test_a_doubtful_find_of_the_last_listening_has_no_word(self):
        """Heard by it alone, where the others wrote "yet": the mute stays, and nothing is said in it."""
        card = mute(10.6, .4, "shit", last_listen={"doubtful": True, "lone": True, "first": "yet"})
        r, info = cover([card], [cue(10, 2, "Not yet, no.")])
        self.assertEqual((r[0]["word"], r[0]["lines"], info["none"]), (None, [], 1))
        self.assertTrue(r[0]["why"])
        r = cover([mute(10.6, .4, "shit", last_listen={"doubtful": False})], [cue(10, 2, "Oh shit, no.")])[0]
        self.assertTrue(r[0]["word"])

    def test_gods_name_in_earnest(self):
        for tier in ("PG", "G"):
            r = cover([mute(11, .4, "God")], [cue(10, 3, "God came down from heaven.")], tier)[0][0]
            self.assertEqual(r["word"], "The Lord")


    def test_where_the_one_word_does_not_fit_the_background_stays(self):
        """pairs.py: no other word is looked for. The line, printed or said again whole, still has it."""
        for text, line in (("shit", "Don't shit me, Paul."), ("piss", "I have to piss."), ("screwed", "We're screwed.")):
            for tier in ("PG", "G"):
                r, info = cover([mute(10.6, .4, text)], [cue(10, 2, line)], tier)
                self.assertEqual((r[0]["word"], info["word"], len(r[0]["lines"])), (None, 0, 1), (text, tier))
                self.assertNotIn(lineword.MASK, r[0]["lines"][0]["text"])
                self.assertNotIn(text, r[0]["lines"][0]["text"])


class ReadAnotherWay(unittest.TestCase):
    """A mute for what the subtitle says another way (lineword.unsaid): the voice says what is read."""

    def test_one_word_has_its_word(self):
        for tier in ("G", "PG"):
            (r,), _info = cover([mute(10.6, .5, "naked", unsaid=True)], [cue(10, 2, "The girl was naked there.")], tier)
            self.assertFalse(r["wide"])
            shown = lineword.fit([dict(id="a", start_frame=240, end_frame=288, text="The girl was naked there.")], [], RATE, tier,
                                 heard=True)[0][0]["text"]
            self.assertIn(r["word"], shown, tier)

    def test_beside_another_mute_it_changes_nothing(self):
        """The same word with a card of its own was looked for twice, and the voice said the next line as well."""
        cues = [cue(10, 2, "Mabel hates a mongoloid."), cue(12.1, 2, "Mabel saw no mongoloid.")]
        for more in ({}, {"slot": True}):
            other = mute(11, .7, "mongoloid.", **more)
            alone = cover([other], cues, "G")[0]
            both = cover([other, mute(11.1, .5, "mongoloid.", unsaid=True)], cues, "G")[0]
            self.assertEqual([(r["word"], r["wide"], r["lines"]) for r in both], [(r["word"], r["wide"], r["lines"]) for r in alone])

    def test_the_voice_has_what_the_caption_has_in_that_place(self):
        """By itself the phrase was "chest", and the caption beside it said "you"."""
        for line, at, phrase, says in (("Would they pierce your nipples, then?", 10.9, "your nipples,", "you"),
                                       ("It was cold and my nipples hurt.", 11.0, "my nipples", "I"),
                                       ("Please cover your nipples.", 11.3, "nipples.", "shoulders")):
            for tier in ("G", "PG"):
                (r,), _info = cover([mute(at, .6, phrase, unsaid=True)], [cue(10, 2, line)], tier)
                self.assertEqual((r["word"], r["lines"]), (says, []), (line, tier))

    def test_a_mute_inside_the_phrase_does_not_say_what_is_looked_for(self):
        """The voice said "chest" for the one word, over the whole phrase: "pierce chest"."""
        line = [cue(10, 2, "Would they pierce your nipples, then?")]
        for ms in ([mute(10.9, .6, "your nipples,", unsaid=True), mute(11.1, .4, "nipples")],
                   [mute(11.0, .5, "nipples,"), mute(10.9, .6, "your nipples", unsaid=True)]):
            (r,), _info = cover(ms, line, "G")
            self.assertEqual((r["word"], r["lines"]), ("you", []))

    def test_where_the_words_round_it_changed_too_the_line_is_said(self):
        """"gave him oral sex" is "kissed him": no word of it stands for the last two, one of which the list mutes itself."""
        (r,), _info = cover([mute(10.6, .7, "oral sex", unsaid=True)], [cue(10, 2, "She gave him oral sex in the car.")], "G")
        self.assertEqual((r["word"], [x["text"] for x in r["lines"]]), (None, ["She kissed him in the car."]))

    def test_heard_and_not_read_it_is_looked_for_in_what_was_heard(self):
        words = [{"text": w, "start_cs": 1000 + 30 * i, "end_cs": 1025 + 30 * i, "prob": .9} for i, w in
                 enumerate("They would pierce your nipples there".split())]
        (r,), _info = muteword.cover([mute(10.9, .55, "your nipples", unsaid=True)], [cue(10, 2, "Nobody here said it.")], words, RATE, LX, "G")
        self.assertEqual((r["word"], r["lines"]), ("you", []))
        (r,), _info = cover([mute(10.6, .5, "naked", unsaid=True)], [cue(10, 2, "Nobody here said it.")], "G")
        self.assertEqual((r["word"], r["lines"]), ("undressed", []))

    def test_of_two_lines_it_is_the_one_it_is_said_in(self):
        cues = [cue(10, 2, "Please cover your nipples."), cue(12.1, 2, "Would they pierce your nipples, then?")]
        (r,), _info = cover([mute(12.9, .6, "your nipples,", unsaid=True)], cues, "G")
        self.assertEqual(r["word"], "you")

    def test_a_phrase_without_a_word_of_its_own_has_its_line(self):
        (r,), _info = cover([mute(10.6, .9, "in my clit.", unsaid=True)], [cue(10, 2, "One in my clit.")], "G")
        self.assertIsNone(r["word"])
        self.assertEqual(len(r["lines"]), 1)
        self.assertNotIn("clit", r["lines"][0]["text"])
        self.assertNotIn(lineword.MASK, r["lines"][0]["text"])


class WideStretches(unittest.TestCase):
    CUES = [cue(10, 2, "Get in here!"), cue(12, 2, "Get the fuck out of my way."),
            cue(14, 2, "Okay, okay.")]

    def test_a_stretch_far_longer_than_its_word_is_said_again_whole(self):
        r, info = cover([mute(10, 6, "fuck", slot=True)], self.CUES)
        self.assertTrue(r[0]["wide"])
        self.assertEqual([x["text"] for x in r[0]["lines"]],
                         ["Get in here!", "Get the flip out of my way.", "Okay, okay."])
        self.assertEqual((info["line"], info["word"]), (1, 0))

    def test_by_its_length_alone_too(self):
        self.assertTrue(cover([mute(11, 3, "fuck")], self.CUES)[0][0]["wide"])
        self.assertFalse(cover([mute(12.4, .6, "fuck")], self.CUES)[0][0]["wide"])

    def test_a_word_vidangel_does_not_name_is_not_guessed(self):
        """What may be said round it is cleartalk.py's, and the row says that its lines were made so."""
        plain = [cue(10, 2, "I had it in storage."), cue(12, 2, "It was out five days.")]
        r, info = cover([mute(10, 5, None, slot=True)], plain)
        self.assertEqual((r[0]["lines"], info["none"]), ([], 1))
        self.assertTrue(r[0]["cleared"] and r[0]["why"])
        # Found: one of the lines there says it in words our list has.
        said = plain + [cue(14, 2, "Some dickless piece of junk did it.")]
        r = cover([mute(10, 6, None, slot=True)], said, "G")[0]
        self.assertEqual(len(r[0]["lines"]), 2)             # that one is left out, and the two stay
        self.assertNotIn("dick", " ".join(x["text"] for x in r[0]["lines"]))

    def test_nobody_speaking_says_so(self):
        r, _i = cover([mute(50, 7.5, None, slot=True)], self.CUES)
        self.assertEqual(r[0]["why"], "the subtitles have nobody speaking here")

    def test_a_line_in_an_attack_is_still_said_where_the_film_is_heard(self):
        """Only a black, silent picture leaves such a line out (lineword.fit); here the scene is
        seen and heard, and the mute is one word of it."""
        attack = {"id": "a", "start_frame": 0, "end_frame": 2400, "category": "nudity",
                  "label": "Sexual assault", "decision": "blackout"}
        r = cover([attack, mute(12.4, .5, "fuck")], [cue(12, 2, "Get the fuck off him!")])[0]
        self.assertEqual(r[0]["word"], "flip")


class WhatIsNotAnswered(unittest.TestCase):
    CUES = [cue(10, 2, "Shut the fuck up!")]

    def test_a_silent_black_screen_belongs_to_pass2(self):
        m = mute(10.6, .4, "fuck")
        self.assertEqual(cover([m], self.CUES, quiet=[(240, 300)])[0], [])
        self.assertEqual(len(cover([m], self.CUES, quiet=[(260, 300)])[0]), 1, "partly outside")

    def test_the_quiet_is_what_where_silent_really_answers(self):
        """It gives {"start_frame", "end_frame"}. Unpacked as (lo, hi) that dropped every mute of the
        film and said nothing (found by voices and the hub, 2026-12-29)."""
        ms = [mute(10.6, .4, "fuck"), mute(30.6, .4, "fuck")]
        cues = self.CUES + [cue(30, 2, "Shut the fuck up!")]
        black = [{"start_frame": 240, "end_frame": 300, "boxes": []}]
        quiet = spoken.where_silent(black, [(240, 300)])
        self.assertEqual(len(quiet), 1)
        rows, info = cover(ms, cues, quiet=quiet)
        self.assertEqual([r["ids"] for r in rows], [[ms[1]["id"]]])
        self.assertEqual((info["stretches"], info["black"]), (1, 1))
        self.assertEqual((rows, info), cover(ms, cues, quiet=[(240, 300)]))

    def test_a_quiet_nobody_can_read_is_an_error_not_a_film_without_mutes(self):
        for junk in ([{"lo": 1, "hi": 2}], [5], [(1,)], ["ab"], [None]):
            with self.assertRaises(ValueError, msg=junk):
                cover([mute(10.6, .4, "fuck")], self.CUES, quiet=junk)

    def test_a_word_only_a_marked_slot_can_name_is_covered(self):
        """slotfit.ONLY_WHERE_MARKED and ONLY_WHERE_WRITTEN: words of no list, muted where VidAngel
        marks a slur or a sexual reference, or writes the very word."""
        for form in sorted(slotfit.ONLY_WHERE_WRITTEN.union(*slotfit.ONLY_WHERE_MARKED.values())):
            for tier in TIERS:
                line = ("He said to %s up over there." if form.startswith("screw") else "He said the %s was over there.") % form
                r = cover([mute(11, .4, form)], [cue(10, 3, line)], tier)[0][0]
                self.assertTrue(r["word"], (form, tier, r))
                self.assertNotIn(form, r["word"].split())
                self.assertTrue(r["lines"], (form, tier, r))
                self.assertNotIn(form, r["lines"][0]["text"].lower().split())

    def test_a_word_of_every_day_has_a_clean_one_that_fits_its_line(self):
        for form, line, want in (
                ("jew", "That Jew lawyer called.", "That old lawyer called."),
                ("jew", "Don't try to jew me down.", "Don't try to talk me down."),
                ("nips", "The Nips are coming.", "The fellas are coming."),
                ("nips", "I can see your nips.", "I can see your elbows."),
                ("yellow", "You're yellow.", "You're chicken."),
                ("yellow", "You yellow coward.", "You lousy coward."),
                ("skinny", "There's a skinny on the roof.", "There's a local on the roof."),
                ("wank", "I had a wank.", "I had a break.")):
            for tier in TIERS:
                self.assertEqual(cover([mute(11, .4, form)], [cue(10, 3, line)], tier)[0][0]["lines"][0]["text"], want)

    def test_what_stands_for_the_name_does_not_sound_like_it(self):
        """A voice says it. "Cheeses" was written down as the name in 2 of 9 takes."""
        for said, line in ((["jesus"], "Jesus, that hurt."), (["jesus", "christ"], "Jesus Christ, that hurt."),
                           (["badasses"], "Those badasses.")):
            ms = [mute(10.4 + .5 * i, .4, w) for i, w in enumerate(said)]
            new = cover(ms, [cue(10, 3, line)], "G")[0][0]["lines"][0]["text"].lower()
            self.assertNotRegex(new, r"chees|jee|geez|\brice\b", (said, new))

    def test_no_clean_word_below_g_is_a_slur_vidangel_marks_itself(self):
        """"tramp" stood in for four words at PG, and VidAngel mutes "tramp"."""
        import plainword
        import sillyword
        slurs = slotfit.ONLY_WHERE_MARKED["slur"] | {"tramp", "tramps", "ho", "hoe", "skank", "hooker"}
        for table in (sillyword.SILLY, plainword.TABLE):
            for word, clean in table.words.items():
                if not callable(clean):
                    self.assertFalse(set(" ".join(clean).lower().split()) & slurs, (word, clean))

    def test_only_what_the_edition_mutes(self):
        for more in ({"decision": "keep"}, {"category": "violence"}, {"end_frame": 0}):
            self.assertEqual(cover([dict(mute(10.6, .4, "fuck"), **more)], self.CUES)[0], [])

    def test_junk_and_nothing(self):
        self.assertEqual(muteword.cover(None, None, None, RATE, LX, "G"),
                         ([], {"stretches": 0, "word": 0, "line": 0, "none": 0, "black": 0}))
        self.assertEqual(len(cover([None, {}, mute(10.6, .4, "fuck")], [None, {}] + self.CUES)[0]), 1)
        self.assertEqual(muteword.cover([mute(1, 1, "fuck")], self.CUES, [], "", LX, "G")[0], [])

    def test_nothing_given_is_changed(self):
        ms, cues = [mute(10.6, .4, "fuck")], copy.deepcopy(self.CUES)
        before = copy.deepcopy((ms, cues))
        cover(ms, cues, "G")
        self.assertEqual((ms, cues), before)


class NoMutedWordIsEverSaid(unittest.TestCase):
    def test_for_every_word_of_the_list_at_every_level(self):
        """The one that matters: the words go to a voice as they are."""
        for tier in TIERS:
            for form in sorted(LX.index):
                for line in ("What the %s is that?", "He's a %s, Paul.", "%s!", "You %s me off."):
                    for ms in ([mute(10.5, .6, form)], [mute(10, 4, form, slot=True)]):
                        r = cover(ms, [cue(10, 3, line % form)], tier)[0][0]
                        for text in [r["word"] or ""] + [x["text"] for x in r["lines"]]:
                            for w in text.split():
                                hit = LX.match_any(w)
                                self.assertFalse(hit, (tier, form, line, text))

    def test_nor_is_a_line_lost_for_one(self):
        """2026-12-29: "dickless" had a rule of its own in lineword until the list learned the word.
        The two together left a word neither knew, and the line was not said at all."""
        lx = lexicon.Lexicon(lexicon.DEFAULT_ENTRIES + [("dickless", "sexual", 3, ["slopes"])])
        for tier in TIERS:
            for form in sorted(LX.index) + ["dickless"]:
                line = "Some %s piece of junk did it." % form
                cat, _sev, base = lx.match_any(form)
                # What VidAngel does not name can only be found by a slur, a body or the act.
                nameless = cat in ("slur", "sexual") or base == "fuck"
                r = muteword.cover([mute(10, 6, None if nameless else form, slot=True),
                                    mute(11, .4, form)],
                                   [cue(10, 4, line)], [], RATE, lx, tier)[0][0]
                self.assertEqual("cleared" in r, nameless)
                if not nameless:            # else the line may be what is marked (cleartalk.py)
                    self.assertEqual(len(r["lines"]), 1, (tier, form, r))
                self.assertNotIn(form, " ".join(x["text"] for x in r["lines"]).lower().split(), (tier, form))


if __name__ == "__main__":
    unittest.main()
