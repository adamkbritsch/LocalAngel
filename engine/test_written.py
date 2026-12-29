"""Which of VidAngel's marks are SEEN in the picture and not (only) said. Every sentence here is made up:
what VidAngel's people wrote is not in this repository."""
import unittest

import written

SEEN, SAID, BOTH = (True, False), (False, True), (True, True)


def tag(text, leaf=99, kind="audiovisual", cat="language", root="Sexual Reference", **more):
    return dict({"description": text, "leaf_id": leaf, "type": kind, "mapped_to": cat, "root": root}, **more)


class OfTests(unittest.TestCase):
    """written.of(tag) -> (it is seen, it is said)."""

    def all(self, answer, *sentences, **more):
        for s in sentences:
            self.assertEqual(written.of(tag(s, **more)), answer, s)

    # ---- the hidden heading: a swear word that is seen ----
    def test_a_leaf_of_the_hidden_heading_is_seen_whatever_its_text(self):
        for leaf in written.TWIN:
            self.assertEqual(written.of(tag("d*rn", leaf=leaf, cat="unmapped", root="")), SEEN, leaf)
            self.assertEqual(written.of(tag("", leaf=leaf, cat="unmapped", root="")), SEEN, leaf)

    def test_one_of_them_of_which_only_the_sound_is_taken_is_a_word_like_any_other(self):
        self.assertEqual(written.of(tag("d*rn", leaf=75, kind="audio", cat="unmapped", root="")), SAID)

    def test_its_twin_is_thirteen_before_it(self):
        self.assertEqual((written.TWIN[74], written.TWIN[75], written.TWIN[77]), (61, 62, 64))
        self.assertEqual(len(written.TWIN), 13)

    # ---- one word, or nothing ----
    def test_a_single_word_is_said_as_far_as_the_list_can_tell(self):
        self.all(SAID, "d*rn", "the d-word", "", "son of a gun")

    def test_what_is_not_a_word_mark_is_neither(self):
        self.assertEqual(written.of(tag("A sign over a door mentions a brothel.", cat="violence", root="Gore")), (False, False))
        for junk in (None, 7, {}, {"leaf_id": "x"}, {"mapped_to": "language"}):
            self.assertIn(written.of(junk), ((False, False), SAID))

    # ---- things that can only be read ----
    def test_a_thing_people_write_on(self):
        self.all(SEEN, "A billboard by the motorway jokes about sex.", "Two window stickers refer to sex.",
                 "A placard mentions a brothel.", "A headline names a pimp.", "A newspaper article is about an affair.",
                 "An e-mail mentions a one-night stand.", "A web page on affairs is seen.", "A computer screen shows a love story.",
                 "The cover of a novel implies an affair.", "A neon sign with a rude word is visible.",
                 "Graffiti on a bridge refers to a mayor as a fool.", "A list of wishes includes a lover.",
                 "An online comment is about a woman's legs.", "A magazine ad crudely references men's bodies.")

    def test_what_stands_in_the_credits(self):
        self.all(SEEN, "A song title refers to a lover.", "A song named in the credits has a rude title.",
                 "A credit for a dancer is shown.", "The title of a song includes the word saucy.",
                 "A joke about a man's size is seen in the credits.", "A caption calls a baker a thief.")

    def test_words_that_are_seen_or_written_somewhere(self):
        self.all(SEEN, "A rude word is painted on a barn.", "A crude phrase can be seen on a window.",
                 "Rude words for a lover are scratched into a desk.", "Sex is written on a blackboard.",
                 "References to lovers are seen written on a fence.", "A crude remark is visible.",
                 "Several insults towards a man, a boy and a girl fill the screen.",
                 "Rude words for a baker and a florist are written on a wall.",
                 "The word saucy is shown.", "Insults fill a phone's screen.",
                 "A term for a lover is visible in a text message.", "A rude password is typed into a phone.",
                 "A racist comment is seen on a card pinned to a door.")

    def test_a_message_somebody_wrote(self):
        self.all(SEEN, "A woman's text message calls a man a fool.", "A text message between a boy and a girl mentions a lover.",
                 "A text message asks if a man is single.", "Two rude messages are seen on a phone.",
                 "A boy's list of plans includes a kiss.", "A sailor's record, seen on a computer, mentions a brothel.")

    def test_somebody_who_wears_holds_or_writes_it(self):
        self.all(SEEN, "A man wears a cap with a rude word on it.", "A boy is seen holding a card that says, kiss me.",
                 "A teenage girl's jacket has a crude phrase on it.", "Two women wear rude shirts.",
                 "A woman's shirt refers to her legs.", "A man's cap says fool on it.",
                 "A man and a woman have a conversation about a kiss over text messaging.",
                 "A girl types the word sex into a phone.", "A man writes a love scene on a typewriter.",
                 "A man sends a woman a suggestive text message.", "A boy and a girl exchange suggestive messages.",
                 "A girl texts another girl about a kiss.", "Printed out text messages use a rude word.",
                 "Several signs declare a man a thief.", "A girl writes the word sex.", "A man with a rude tattoo is seen.",
                 "A man is seen with a crude phrase tattooed on his back.")

    def test_something_silent_beside_it_changes_nothing(self):
        self.all(SEEN, "A baker shows a book to a boy. The cover of the book implies an affair.",
                 "A man looks at a poster. The poster has a rude word on it.")

    # ---- said ----
    def test_somebody_speaks(self):
        self.all(SAID, "A man mentions a magazine.", "A woman makes a joke about a poster.", "Two men talk about a website.",
                 "A boy asks about a word on a wall.", "A girl calls a boy a rude name.", "A florist uses a crude word.",
                 "A woman says the name of a cake is a rude word.", "She refers to finding photographs on a phone.",
                 "Several women discuss a headline.", "A creature calls a man a string of names.",
                 "The comedian talks about rude messages.", "A boy tells a girl to take her shirt off during a video chat.",
                 "A man and a woman talk about text messages.")

    def test_what_somebody_says_was_seen_or_written_is_only_said(self):
        self.all(SAID, "A woman tells a man that her tattoo is only visible when she swims.",
                 "A man says a sign on the door is rude.", "A boy asks a man if he has seen her shirt.",
                 "A woman says another woman has not seen the word on the wall.")

    def test_a_verb_nobody_listed_is_still_somebody_doing_something(self):
        """The mute must stay: who grabs a notebook may well be the one who swears."""
        for s in ("A boy grabs another boy's notebook and makes fun of it.", "A teacher grabs a pupil's notebook and jeers.",
                  "A baker flings papers about and curses.", "Two pilots sign papers and laugh about an affair."):
            self.assertTrue(written.of(tag(s))[1], s)

    def test_what_is_read_out_is_said(self):
        self.all(SAID, "A woman reads a rude letter out loud.", "A man reads a crude card.",
                 "A boy is reading aloud from a book about lovers.", "A girl reads a headline that refers to a kiss.")

    def test_what_is_heard_or_sung_is_said(self):
        self.all(SAID, "The word is heard in a song.", "A song mentions a brothel.", "Rude lyrics are heard.",
                 "A man sings about a lover.", "A crude word is used.")

    def test_a_paper_or_a_shirt_with_no_words_is_no_writing(self):
        self.all(SAID, "A man signs a paper and talks about an affair.", "A man signs papers as he says that he is alone.", "A man holds a magazine and talks about a date.",
                 "A boy said he had his hand under a girl's shirt.")

    # ---- both ----
    def test_a_sentence_for_each(self):
        self.all(BOTH, "A sailor makes a joke about an affair. A poster with a crude phrase is visible.",
                 "Rude lyrics are heard. A boy wears a shirt with a crude word on it.",
                 "Crude names are written on a board. A teacher talks about sex.",
                 "A phrase is painted on a ship. A sailor says that he loves a man.")

    def test_at_the_same_time_in_one_sentence(self):
        self.all(BOTH, "A man and a caption reference an affair.", "A woman laughs and talks about a lover while a sign with a rude word is shown.",
                 "Several crude terms are shown as a man asks which one he should use.",
                 "A headline refers to an affair, and a boy reads it out loud.",
                 "A newspaper and a man's voice describe an affair.", "Texts and two girls argue about a kiss.",
                 "A woman talks about sex while a man is holding a book with sex in the title.")

    def test_a_statement_somebody_makes_in_a_message_may_be_spoken_too(self):
        self.all(BOTH, "A woman says she is lonely in a text message.")

    def test_captions_may_stand_for_what_is_said(self):
        """A film captions talk that is hard to hear, or in another language. One caption is writing over a picture."""
        self.all(BOTH, "Captions refer to a lover.", "Subtitles show a sailor describing a kiss.",
                 "The captions are shown with a florist calling a baker a thief.")
        self.all(SEEN, "A caption is shown that calls a baker a thief.")

    def test_who_is_labelled_something_may_have_been_called_it(self):
        self.all(BOTH, "A goat is labelled a fool.")

    def test_an_advertisement_may_be_on_paper_or_on_television(self):
        self.all(BOTH, "An advertisement refers to pleasure.", "The name of a bank is a rude joke.")
        self.all(SEEN, "A written advertisement refers to pleasure.", "An advertisement about surgery is seen.")

    # ---- a symbol is no word ----
    def test_a_symbol_is_seen_and_there_is_nothing_to_read(self):
        for s in ("A swastika hangs over a bakery.", "Swastikas on a fence are zoomed in on.", "A baker wears a swastika.",
                  "A sailor has a swastika tattoo.", "Two swastika signs are shown.", "Boys hold swastika posters.",
                  "A confederate flag is seen on a barn.", "Pictures of the KKK and of swastikas are shown.",
                  "Swastikas, KKK members, racial flags and rude images are visible.",
                  "A florist wears an offensive costume as a caricature of a baker.",
                  "Sailors wear swastikas. A swastika sign is seen."):
            self.assertTrue(written.symbol(tag(s, leaf=101)), s)
            self.assertEqual(written.of(tag(s, leaf=101)), SEEN, s)

    def test_a_symbol_with_words_beside_it_is_writing(self):
        """It is looked for. Where something nobody listed stands beside it the mute stays as well."""
        for s in ("White power and swastikas are seen.", "Swastikas, flags and rude descriptions are shown on a wall.",
                  "A rude remark and a swastika are painted on a barn.", "KKK is painted on a door.",
                  "KKK is seen on a sheet of paper.", "Rude remarks about the KKK are shown."):
            self.assertFalse(written.symbol(tag(s, leaf=101)), s)
            self.assertTrue(written.of(tag(s, leaf=101))[0], s)

    def test_a_symbol_beside_somebody_who_speaks_is_what_is_said(self):
        """The mute stays, and nothing is looked for."""
        for s in ("Swastikas are seen. A sailor mentions the KKK.", "A swastika is seen on a gate. White power is shouted by a crowd.",
                  "A baker wears an offensive costume. He speaks to a florist and laughs."):
            self.assertEqual(written.of(tag(s, leaf=101)), SAID, s)
            self.assertFalse(written.symbol(tag(s, leaf=101)), s)

    def test_who_talks_of_one_shows_none(self):
        for s in ("A sailor mentions a swastika.", "Two bakers talk about a rude costume.", "A florist jokes about her flag."):
            self.assertEqual(written.of(tag(s)), SAID, s)
            self.assertFalse(written.symbol(tag(s)), s)
        self.assertFalse(written.symbol(tag("A swastika is seen on a gate.", kind="audio")))
        self.assertFalse(written.symbol(tag("A swastika is seen on a gate.", cat="violence", root="Gore")))
        self.assertFalse(written.symbol(tag("d*rn", leaf=74, cat="unmapped", root="")))
        for junk in (None, 7, {}, {"mapped_to": "language"}):
            self.assertFalse(written.symbol(junk))

    # ---- the sound is only given back where nobody could be speaking ----
    def test_a_written_word_of_which_vidangel_takes_the_sound_keeps_its_mute(self):
        self.all(BOTH, "Several crude comments are seen on a computer.", kind="audio")
        self.all(BOTH, "Several crude comments are seen on a computer.", kind=None)

    def test_a_thing_of_which_nothing_is_told_is_looked_for_and_keeps_its_mute(self):
        self.all(BOTH, "A crude meme.", "A billboard with a rude joke.")

    def test_a_sentence_nobody_can_read_stays_said(self):
        self.all(SAID, "Something about a poster.", "Sex.", "dirty magazine")


if __name__ == "__main__":
    unittest.main()
