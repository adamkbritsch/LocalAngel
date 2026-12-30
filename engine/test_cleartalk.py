"""What may still be said of a talk that is silenced for what it says (cleartalk.py). Every line here is
made up."""
import re
import unittest

import cleartalk
import lineword

RATE = "24"
TIERS = ("G", "PG", "PG-13")


def row(a, text, b=None, **more):
    return dict({"id": "r%s" % a, "start_frame": int(a * 24), "end_frame": int((b or a + 2) * 24), "text": text}, **more)


def mark(a, b, label="language", **vidangel):
    return {"id": "m%s" % a, "category": "language", "label": label, "decision": "mute", "text": "",
            "start_frame": int(a * 24), "end_frame": int(b * 24), "vidangel": dict({"slot": True}, **vidangel)}


def talk(lines, tier="G", marks=None, **more):
    """[text]: these lines, two seconds each and straight after one another, under one mark."""
    rows = [row(i * 2, t, under=True, **more) for i, t in enumerate(lines)]
    out, _info = lineword.fit(rows, marks or [mark(0, 2 * len(lines))], RATE, tier, heard=True)
    return [" ".join(r["text"].split()) for r in out]


class TheAct(unittest.TestCase):
    def test_it_is_the_same_harmless_thing_through_the_whole_talk(self):
        for tier in TIERS:
            self.assertEqual(
                talk(["Now? A blow job?", "She gave me a blow job on the train to Boston.", "And nobody on the train said a word."], tier),
                ["Now? A foot rub?", "She gave me a foot rub on the train to Boston.", "And nobody on the train said a word."])

    def test_in_a_talk_about_feet_it_is_a_kiss(self):
        got = " ".join(talk(["He gave her a foot massage.", "That's not the same as a blow job."]))
        self.assertIn("foot massage", got)
        self.assertNotIn("rub", got)
        self.assertIn("kiss", got)

    def test_another_talk_has_its_own(self):
        rows = [row(0, "She gave him a blow job.", under=True), row(60, "Did he kiss her?", under=True), row(62, "He slept with my cousin.", under=True)]
        got = [r["text"] for r in lineword.fit(rows, [mark(0, 2), mark(60, 64)], RATE, "PG", heard=True)[0]]
        self.assertEqual(got[0], "She gave him a foot rub.")
        self.assertNotIn("foot rub", " ".join(got[1:]))


class OneArticle(unittest.TestCase):

    def test_the_thing_fits_the_word_before_it(self):
        for line, want in (("No oral sex.", "No foot rub."), ("Her blow job was late.", "Her foot rub was late."), ("Give her a blow job.", "Give her a foot rub."), ("Mabel's blow job.", "Mabel's foot rub."),
                           ("It's oral sex.", "It's a foot rub."), ("5, blow job.", "5, a foot rub."), ("Some blow jobs.", "Some foot rubs.")):
            self.assertEqual(cleartalk.job(line, "rub"), want)


class WhatIsLeftOut(unittest.TestCase):
    def test_a_body_a_fluid_or_a_double_meaning(self):
        for line in ("He has a tight little bottom.", "It dripped down her chin.", "I'm almost there.", "You want me to swallow?",
                     "She did him in the car.", "I want it so bad.", "He couldn't keep it up.", "She'll do anything for twenty bucks.",
                     "I like them young.", "Show me what you've got.", "She works the street.", "Let me see them."):
            for tier in TIERS:
                self.assertEqual(talk(["I'll give you a blow job.", line], tier), ["I'll give you a foot rub."], (tier, line))

    def test_what_is_said_of_a_people(self):
        for line in ("Those people are all the same.", "They should go back where they came from.", "You people never learn.", "His kind isn't welcome here."):
            self.assertEqual(talk(["We leave at nine.", line]), ["We leave at nine."], line)

    def test_a_word_nobody_has_read(self):
        self.assertEqual(talk(["I'll give you a blow job.", "He has a frobnicated wug."]), ["I'll give you a foot rub."])

    def test_only_the_clause_goes_and_what_is_left_is_a_sentence(self):
        self.assertEqual(talk(["He found a letter, so he took it to the station, in his crotch."]), ["He found a letter, so he took it to the station."])
        for got in talk(["This is between me, you, and that horny goat."]):
            self.assertNotIn("between me", got)

    def test_what_hangs_on_it_goes_too(self):
        self.assertEqual(talk(["I'll give you a blow job.", "Your nipples are so hard.", "I like that too."]), ["I'll give you a foot rub."])

    def test_a_question_is_all_or_nothing(self):
        self.assertEqual(talk(["I'll give you a blow job.", "Do you think he knows, or is it the lube?"]), ["I'll give you a foot rub."])


class WhatStays(unittest.TestCase):
    STORY = ("Where did you park the car?", "Turn the radio down.", "We have to leave before they find us.", "I know who sent you.",
             "He was here an hour ago.", "It's none of your business.", "I've got a bad feeling about this.", "How long have you lived here?",
             "My battery is dying.", "See you on Monday.")

    def test_a_line_that_only_carries_the_story_stays_word_for_word(self):
        for tier in TIERS:
            for line in self.STORY:
                self.assertEqual(talk(["I'll give you a blow job.", line], tier)[1:], [line], (tier, line))

    def test_a_name_is_no_unknown_word(self):
        rows = [row(0, "I'll give you a blow job.", under=True), row(2, "Thank you, Ottoline.", under=True, names=["Ottoline"])]
        self.assertEqual([r["text"] for r in lineword.fit(rows, [mark(0, 4)], RATE, "G", heard=True)[0]][1:], ["Thank you, Ottoline."])
        self.assertEqual(cleartalk.names_in(["So, Ottoline, sit down.", "The boat left.", "I saw the Boat."]), frozenset(["Ottoline"]))

    def test_a_swear_word_there_gets_its_clean_one(self):
        rows = [row(0, "I'll give you a blow job.", under=True), row(2, "What the \u2014 is going on?", under=True, muted=["hell"])]
        for tier in TIERS:
            got = [r["text"] for r in lineword.fit(rows, [mark(0, 4)], RATE, tier, heard=True)[0]]
            self.assertTrue(re.match(r"What the \w+ is going on\?$", got[1]), got)
            self.assertNotIn("hell", got[1])
        for on, tier, want in ((True, "G", "hiccup"), (True, "PG-13", "hiccup"), (False, "PG", "blazes"), (False, "G", "blazes")):
            self.assertEqual(lineword.fit(rows, [mark(0, 4)], RATE, tier, heard=True, silly=on)[0][1]["text"], "What the %s is going on?" % want)

    def test_a_line_that_is_under_no_mark_is_the_films_own(self):
        rows = [row(0, "I'll give you a blow job.", under=True), row(30, "They have a lamb in the shed.")]
        self.assertEqual(lineword.fit(rows, [mark(0, 2)], RATE, "PG", heard=True)[0][1]["text"], "They have a lamb in the shed.")

    def test_a_caption_that_is_missing_makes_no_one_sentence_of_two(self):
        rows = [row(0, "I'll give you a blow job.", under=True), row(2, "He knew that if the horny goat", under=True),
                row(9, "Your father built this house.", under=True)]
        self.assertEqual([r["text"] for r in lineword.fit(rows, [mark(0, 11)], RATE, "G", heard=True)[0]][-1], "Your father built this house.")


class NothingFound(unittest.TestCase):
    """The marked line may be one of harmless words alone. If nothing there was recognised, it is."""

    def test_nothing_is_said(self):
        for tier in TIERS:
            self.assertEqual(talk(["Where did you park the car?", "She used to dance at the club."], tier), [])

    def test_a_swear_word_is_not_what_it_was_marked_for(self):
        rows = [row(0, "What the \u2014 is going on?", under=True, muted=["hell"]), row(2, "They can't drive.", under=True)]
        self.assertEqual(lineword.fit(rows, [mark(0, 4)], RATE, "G", heard=True)[0], [])

    def test_what_was_found_under_one_mark_clears_no_other(self):
        rows = [row(0, "I'll give you a blow job.", under=True), row(10, "They can't drive.", under=True)]
        out, info = lineword.fit(rows, [mark(0, 2), mark(10, 12)], RATE, "G", heard=True)
        self.assertEqual([r["text"] for r in out], ["I'll give you a foot rub."])
        self.assertEqual((info["muted"], info["left_out"]), (1, 0))


class TheWords(unittest.TestCase):
    def test_no_harmless_word_is_one_our_lists_mute_or_one_such_a_talk_is_about(self):
        import lexicon
        lx = lexicon.Lexicon(lexicon.DEFAULT_ENTRIES)
        # These two are muted at some levels only, and where they are they stand between marks.
        self.assertEqual([w for w in sorted(cleartalk.HARMLESS) if lx.match_any(w)], ["god", "hell"])
        self.assertEqual(sorted(cleartalk.HARMLESS & (cleartalk._OUT | cleartalk._ABOUT)), [])


if __name__ == "__main__":
    unittest.main()
