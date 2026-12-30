#!/usr/bin/python3
"""The clean words themselves: sillyword.py's engine with its lists (silly, plain, and plain for G)."""
import re
import unittest

import lexicon
import pairs
import plainword
import sillyword
import slotfit

LISTS = (("silly", sillyword.SILLY), ("plain", plainword.TABLE), ("plain at G", plainword.MILD))


def marked(text):
    """"What the [heck]" with each bracketed word muted."""
    return re.sub(r"\[([^\]]*)\]", lambda m: sillyword.OPEN + m.group(1) + sillyword.CLOSE, text)


def slot(text, table=plainword.TABLE):
    return sillyword.bare(sillyword.slots(marked(text), None, table))


def whole(text, table=plainword.TABLE):
    return sillyword.put(marked(text), None, table)


class ThePlainList(unittest.TestCase):
    def test_a_name_is_nobody_s_insult(self):
        """A "Dick" with a capital, in the middle of a sentence, is somebody's name."""
        for _name, table in LISTS:
            self.assertEqual(slot("Ask [Dick] about it.", table), "Ask Rick about it.")
        self.assertEqual(slot("[Dick] is late."), "Clown is late.")

    def test_who_is_prayed_to_is_no_joke_at_any_level(self):
        for _name, table in LISTS:
            for said, want in (("[God] bless you.", "The Lord bless you."),
                               ("May [God] be with you.", "May the Lord be with you."),
                               ("Amen, praise [God].", "Amen, praise the Lord."),
                               ("[Jesus] loves you.", "The Lord loves you."),
                               ("Do you believe in [Jesus] [Christ]?", "Do you believe in the Lord?"),
                               ("I prayed to [Jesus].", "I prayed to the Lord."),
                               # What follows turned the default round on 2026-12-29: these had a funny word each.
                               ("[Christ] died for our sins.", "The Lord died for our sins."), ("The body of [Christ].", "The body of the Lord."),
                               ("[Jesus] [Christ] died for you.", "The Lord died for you."), ("[Jesus] saves.", "The Lord saves."),
                               ("He looks like [Jesus].", "He looks like the Lord."), ("What would [Jesus] do?", "What would the Lord do?"),
                               ("One nation under [God].", "One nation under the Lord."), ("[God] hates me.", "The Lord hates me."),
                               ("[God] doesn't care.", "The Lord doesn't care."), ("And [God] made the sea.", "And the Lord made the sea."),
                               ("She told her [God] loves her.", "She told her the Lord loves her."),
                               ("In [Jesus]' name.", "In the Lord's name."), ("In [Jesus'] name.", "In the Lord's name."),
                               ("[Jesus]'s mother.", "The Lord's mother."), ("It's [God's] will.", "It's the Lord's will."),
                               ("In [Christ's] name.", "In the Lord's name."), ("Our [God's] house.", "Our Lord's house."),
                               # Behind a small word it is "Lord", and never said twice.
                               ("Is there a [God]?", "Is there a Lord?"), ("There is no [God].", "There is no Lord."),
                               ("Our Lord [Jesus] [Christ].", "Our Lord above."), ("The baby [Jesus].", "The baby boy."),
                               ("The Lord our [God].", "The Lord our King."), ("Like [Christ] on the cross.", "Like the Lord on the cross."),
                               ("[God] sometimes tests us.", "The Lord sometimes tests us."), ("He's a [Jesus] freak.", "He's a Bible freak."),
                               ("My [God] is good to me.", "My Lord is good to me."), ("[Jesus] [Christ's] blood.", "The Lord's blood."),
                               # Spoken to.
                               ("[God], please let her live.", "Lord, please let her live."), ("Please [God] no.", "Please Lord no."),
                               ("Thank you, [Jesus].", "Thank you, Lord."), ("Are you there, [God]?", "Are you there, Lord?"),
                               ("My name is [Jesus].", "My name is Jose.")):
                self.assertEqual(slot(said, table), want)

    def test_a_holy_name_called_out_keeps_its_word(self):
        """Alone or cut off by a mark, behind "oh" and the like, or before a sentence that is not about him."""
        for said in ("[Jesus]!", "[Jesus], that hurts!", "[Jesus] that hurts!", "[Jesus] what a mess!", "[Jesus] did you see that?",
                     "[Jesus] it's cold.", "[Jesus]... Look at it.", "[Jesus], Mary and Joseph!", "[Jesus] this is bad."):
            self.assertEqual(slot(said, sillyword.SILLY).split(" ")[0].strip("!,."), "Jinkies", said)
            self.assertEqual(slot(said).split(" ")[0].strip("!,."), "Goodness", said)
        for said, silly, plain in (("[Christ], that hurts!", "Crikey, that hurts!", "Goodness, that hurts!"),
                                   ("Oh, [God], no!", "Oh, golly, no!", "Oh, goodness, no!"), ("Sweet [Christ]!", "Sweet crikey!", "Sweet goodness!"),
                                   ("Holy [fucking] [Christ]!", "Holy fudging crikey!", "Holy flipping goodness!"),
                                   ("I swear to [God].", "I swear to golly.", "I swear to goodness."), ("Thank [God].", "Thank golly.", "Thank goodness."),
                                   ("But [God] I hate this.", "But golly I hate this.", "But goodness I hate this."),
                                   ("[God] is that you?", "Golly is that you?", "Goodness is that you?"),
                                   ("Good [God]!", "Good golly!", "Good grief!"),
                                   ("[Jesus] [H.] [Christ]!", "Jiminy Cricket!", "Good grief!"),
                                   ("[Jesus] [fucking] [Christ]!", "Jiminy Fudging Cricket!", "Good flipping grief!"),
                                   ("For the love of [God]!", "For the love of golly!", "For the love of goodness!"),
                                   ("For [Christ] sake!", "For crikey's sake!", "For goodness' sake!"),
                                   ("For [God's] sakes.", "For golly's sakes.", "For goodness' sakes.")):
            self.assertEqual((slot(said, sillyword.SILLY), slot(said), slot(said, plainword.MILD)), (silly, plain, plain))

    def test_the_old_word_for_black_people_keeps_what_the_line_says(self):
        """A film about segregation is about exactly that: "the fella doctor" says nothing."""
        for _name, table in LISTS:
            for said, want in (("The [Negro] doctor is here.", "The Black doctor is here."),
                               ("He's a [Negro].", "He's a Black man."),
                               ("Well, [Negro], that's it.", "Well, fella, that's it."),
                               ("No [Negroes] allowed.", "No Black folks allowed."),
                               ("The [colored] section's in back.", "The Black section's in back.")):
                self.assertEqual(slot(said, table), want)

    def test_a_word_only_vidangel_mutes_has_a_clean_one_too(self):
        """Our own list does not know these. Its cut is by time, so any word can be under it."""
        for _name, table in LISTS:
            for word in ("hooker prostitute stripper porn porno boobs tit knockers balls nuts boner "
                         "jizz cum anal dildo orgy queer homo wop wops greaseball polack mongoloid "
                         "douche douchebag jerkoff scumbag screw screwed virgin rape raped fart turd "
                         "pecker schlong frigging freaking effing skank pimp orgasm penis vagina "
                         "nipple nipples breasts condom naked horny threesome bloody bollocks "
                         "crotch panties masturbate masturbating hickey").split():
                said = whole("the [%s] thing" % word, table)
                self.assertNotIn(sillyword.OPEN, said, word)
                self.assertNotIn(word, said)

    def test_with_the_picture_showing_nothing_but_the_muted_word_changes(self):
        """The rest of the line is the film's own sound: "a" is heard as "a"."""
        for _name, table in LISTS:
            for said in ("You're an [ass].", "He's an [asshole].", "That's a [goddamn] shame.",
                         "Kiss my [ass].", "I hate [gook] food."):
                kept = re.split(r"\[[^\]]*\]", said)
                self.assertTrue(re.match("^%s.+%s$" % tuple(re.escape(k) for k in kept),
                                         slot(said, table)), (said, slot(said, table)))
        self.assertEqual(slot("He's an [asshole]."), "He's an oaf.")
        self.assertEqual(whole("I hate [gook] food."), "I hate food.")

    def test_a_slur_is_one_plain_word_on_both_lists(self):
        for _name, table in LISTS:
            self.assertEqual(slot("Who is that [nigger]?", table), "Who is that fella?")
            self.assertEqual(slot("Don't call me [retard].", table),
                             "Don't call me dummy." if table is plainword.TABLE else "Don't call me goof.")
            # Two insults set against each other stay two: one line came out as "not a goof, a goof".
            self.assertNotEqual(slot("Not a [mongoloid].", table), slot("Not a [retard].", table))


class ThePlainWordsOfG(unittest.TestCase):
    """The switch "Silly words" off at G. G mutes "jerk", "darn" and "butt" too: they stand for nothing there."""

    def test_no_list_for_g_says_a_word_g_takes_out(self):
        everyday = slotfit._forms()
        lx = lexicon.Lexicon()
        frames = ("%s", "%s!", "You %s.", "You %s him.", "%s you", "He is a %s.", "He is an %s.", "I'm %s.", "a piece of %s", "What the %s is it?",
                  "the %s car", "my %s", "Oh, %s", "holy %s", "poor %s", "go %s yourself", "by %s", "It was a %s of a night.",
                  "He's a little %s of a man.", "I want to %s his wife.", "Not worth a %s.", "It scared the %s out of me.", "I'll be %s.", "%s, no.")
        for name, table, joke in (("silly", sillyword.SILLY, {"golly", "crikey"}), ("plain at G", plainword.MILD, set())):
            for form in sorted(set(lx.index) | set(table.words) | set(sillyword.PLAIN)) + [p for _r, p, _c in table.phrases]:
                for frame in frames:
                    got = sillyword.slots(marked(frame % ("[%s]" % form)), None, table)
                    for new in sillyword._PIECE.findall(got):
                        for w in re.findall(r"[a-z'-]+", new.lower()):
                            if w in ("lord", "lord's", "sleep") or w in joke:      # spoken of: the same word at every level
                                continue
                            self.assertFalse(w in everyday or lx.match_any(w), (name, form, frame, got))

    def test_a_word_beside_a_swear_word_is_milder_there(self):
        self.assertEqual((slot("some [crazy-ass] stuff"), slot("some [crazy-ass] stuff", plainword.MILD)), ("some crazy stuff", "some wild stuff"))


class BesideTheWord(unittest.TestCase):
    """What stands beside a muted word is the film's own, and is heard."""
    # Never after "a" or "an": several, or no name for one.
    NEVER = frozenset("apeshit arsed arses assed asses asskickers asskickin bimbos eggplants horny injuns intercourse laid nipples orgasms "
                      "orgies panties rapes raping rapists virginity".split())

    def test_the_person_stays_where_the_next_word_is_no_name_for_them(self):
        for line in ("What's a %s doing in a bakery?", "The %s sitting here", "a %s named Otto", "Did the %s pay?", "Is that %s leaving?",
                     "I met a %s yesterday", "the %s next door"):
            for word in ("jew", "spic", "gook", "queer"):
                for _name, table in LISTS:
                    got = sillyword.put(line % (sillyword.OPEN + word + sillyword.CLOSE), None, table)
                    self.assertIn("fella", got)
        for line in ("that %s lawyer", "the %s guy", "a %s king"):
            got = sillyword.put(line % (sillyword.OPEN + "spic" + sillyword.CLOSE), None, plainword.TABLE)
            self.assertEqual(got, (line % "").replace("  ", " "))

    def test_every_clean_word_fits_the_article_the_film_says(self):
        for _name, table in LISTS:
            for word in sorted((set(table.words) | set(sillyword.PLAIN)) - self.NEVER):
                article = "an" if word[0] in "aeio" else "a"
                for line in ("He is %s %s.", "What's %s %s doing here?", "He is %s %s lawyer."):
                    got = sillyword.slots(line % (article, sillyword.OPEN + word + sillyword.CLOSE), None, table)
                    new = sillyword._PIECE.search(got)
                    if new:
                        self.assertEqual(new.group(1)[0].lower() in "aeiou", article == "an", (line, word, new.group(1)))


class BothLists(unittest.TestCase):
    def setUp(self):
        self.lx = lexicon.Lexicon()

    def test_every_word_our_list_mutes_has_a_clean_one_wherever_it_stands(self):
        """And no clean word is one the list mutes at ANY level."""
        for name, table in LISTS:
            for form in sorted(self.lx.index):
                for round_it in ("%s", "%s!", "Look at that %s, Paul.", "You %s him.", "%s you",
                                 "Give me a %s.", "He is %s up.", "the %s car", "my %s", "Oh, %s",
                                 "What the %s is it?", "I don't know %s", "holy %s", "a lot of %s",
                                 "an %s", "eating a %s out"):
                    for put in (slot, whole):
                        said = put(round_it % ("[%s]" % form), table)
                        if put is slot and form in said.lower():        # left to the film's background (test_pairs.py)
                            continue
                        for w in said.split():
                            self.assertIsNone(self.lx.match_any(w), (name, form, said))

    def test_a_word_nobody_listed_with_a_listed_one_inside(self):
        self.assertEqual(slot("Un[xfuckingx]", sillyword.SILLY), "Unxfudgingx")
        self.assertEqual(slot("That's [unfuckingbelievable]."), "That's unflippingbelievable.")

    def test_a_joined_word_is_put_right_part_by_part(self):
        self.assertEqual(slot("this [fucked-up] car"), "this flipped-up car")
        self.assertEqual(slot("some [crazy-ass] stuff"), "some crazy stuff")
        self.assertEqual(slot("some [crazy-ass] stuff", sillyword.SILLY), "some crazy-pants stuff")
        self.assertNotIn("bitch", slot("that [bitch-ass] fella", sillyword.SILLY))

    def test_a_clean_word_does_not_sound_like_the_one_it_stands_for(self):
        """These are spoken. "Shiitake" begins with the word itself."""
        for name, table in LISTS:
            for form in sorted(self.lx.index):
                new = whole("[%s]" % form, table).lower()
                for root in ("shi", "fuc", "cun", "nig", "bitc", "cock", "whor"):
                    self.assertNotIn(root, new.replace("machine", ""), (name, form, new))

    def test_the_line_picks_and_line_breaks_and_dashes_make_no_difference(self):
        a = sillyword.seed(marked("- We should have [fucking]\n- shotguns."))
        self.assertEqual(a, sillyword.seed("We should have fucking shotguns"))

    def test_shouted_is_still_shouted(self):
        self.assertEqual(slot("SHUT THE [FUCK] UP!"), "SHUT THE FLIP UP!")


class NoneSoundsLikeTheRealOne(unittest.TestCase):
    """Decided on 2026-12-29: a clean word is no rhyme of the one it stands for, not one sound away from it, and a compound does
    not keep its first half before a second that sounds alike."""

    # What `too_close` takes for close and may stay, with why.
    USUAL = "the mild word everybody says for it"
    HALF = "the half they share is a clean word, and the other half is another one"
    ENDING = "only an ending without stress is the same"
    MAY = {"fudge": USUAL, "fudges": USUAL, "fudged": USUAL, "fudging": USUAL, "fudgin'": USUAL, "fudgers": USUAL, "fudge's": USUAL,
           "for fudge's sake": USUAL, "for fudge's sakes": USUAL, "Jiminy Fudging Cricket": USUAL,
           "jerk": "the clean half of it alone", "jerks": "the clean half of it alone", "chicken": "the clean half of it alone",
           "chickens": "the clean half of it alone", "funny-face": HALF, "funny-faces": HALF, "shrimp-faces": HALF, "acorn-faces": HALF,
           "chicken noodle": HALF, "half-baked": HALF, "boatload": HALF, "boatloads": HALF, "smarty-pants": HALF, "smarty-pantses": HALF,
           "smart aleck": HALF, "tightwad": HALF, "hard case": HALF, "hard cases": HALF, "mind game": HALF, "pancake houses": HALF,
           "roadhouses": HALF, "date for three": HALF, "cabooses": ENDING, "softies": ENDING, "wild parties": ENDING, "dagnabbedest": ENDING}

    @staticmethod
    def answers(v):
        """Every word an entry can answer, asked between many neighbours."""
        if not callable(v):
            return {v} if isinstance(v, str) else set(v or ())
        out = set(v.anyway("", "")) if isinstance(v, pairs.Fitting) else set()
        for before in ("", "I am ", "to ", "his ", "that ", "a ", "so ", "got ", "He ", "mother ", "like a ", "eating a ", "don't ", "oh, "):
            for after in ("", " it.", " you", " off", " up", " around", " on it", "!", " his pants", " him", " himself", " out", " about it"):
                got = v(before, after)
                out |= {got} if isinstance(got, str) else set(got or ())
        return out

    def test_no_pair_of_any_list(self):
        used = set()
        for name, t in (("silly", sillyword.SILLY), ("plain", plainword.TABLE), ("plain at G", plainword.MILD)):
            for src in (t.words, dict((was, some) for _p, was, some in t.phrases), sillyword.PLAIN):
                for was, some in src.items():
                    for new in self.answers(some):
                        new = t.mild(new, "", "") or new
                        if sillyword.too_close(was, new):
                            self.assertIn(new, self.MAY, (name, was, new))
                            used.add(new)
        self.assertEqual(set(self.MAY) - used, set(), "allowed for nothing")

    def test_what_it_tells_apart(self):
        for was, new in (("fucker", "clucker"), ("motherfucker", "mother-plucker"), ("bitch", "witch"), ("damn", "ding-dang"), ("prick", "prickly"),
                         ("crap", "crab"), ("cocksucker", "corn-shucker"), ("twat", "twit"), ("shit", "split"), ("putz", "klutz")):
            self.assertTrue(sillyword.too_close(was, new), (was, new))
        for was, new in (("motherfucker", "marshmallow"), ("bitch", "biscuit"), ("ass", "caboose"), ("damn", "dagnab"), ("shit", "shrimp"),
                         ("hell", "hiccup"), ("crap", "crumbs"), ("bastard", "buzzard"), ("son of a bitch", "son of a biscuit"), ("", ""), ("a", "a")):
            self.assertFalse(sillyword.too_close(was, new), (was, new))


if __name__ == "__main__":
    unittest.main()
