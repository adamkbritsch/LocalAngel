#!/usr/bin/python3
"""The clean words themselves: sillyword.py's engine with its lists (silly, plain, and plain for G)."""
import re
import unittest

import lexicon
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
    def test_what_a_word_becomes_is_read_off_the_words_round_it(self):
        for said, want in (
                ("What the [fuck] is that?", "What the heck is that?"),
                ("[Fuck] are you doing?", "What are you doing?"),
                ("[Fuck] you eating here for?", "Why you eating here for?"),
                ("[Fuck]!", "Shoot!"),
                ("[Fuck] you, Lance!", "Forget you, Lance!"),
                ("[Fuck] pride!", "Forget pride!"),
                ("So, what'd he do, [fuck] her?", "So, what'd he do, mess with her?"),
                ("Hey, [fuck] him, Scotty.", "Hey, forget him, Scotty."),
                ("They don't give a [fuck].", "They don't give a hoot."),
                ("Marsellus [fucked] him up good.", "Marsellus messed him up good."),
                ("don't like to be [fucked] by anybody", "don't like to be messed with by anybody"),
                ("I'm [fucked].", "I'm finished."),
                ("Silly [fuck].", "Silly fool."),
                ("[fucking] up the way he talks", "messing up the way he talks"),
                ("Why are you [fucking] freaking out?", "Why are you flat-out freaking out?"),
                ("I'm [fucking] going.", "I'm freaking going."),
                ("This [shit] is between me and you.", "This stuff is between me and you."),
                ("[Shit], man!", "Shoot, man!"),
                ("Foot massages don't mean [shit].", "Foot massages don't mean squat."),
                ("this piece of [shit]", "this piece of junk"),
                ("You're full of [shit].", "You're full of it."),
                ("He overcharged the [shit] out of me.", "He overcharged the stuffing out of me."),
                ("I got to take a [shit].", "I got to take a pit stop."),
                ("the son of a [bitch]", "the son of a gun"),
                ("Does he look like a [bitch]?", "Does he look like a chump?"),
                ("Oh, my [God]!", "Oh, my gosh!"),
                ("Thank [God].", "Thank goodness."),
                ("[Jesus] [Christ]!", "Jeez Louise!"),
                ("You [pissed] me off, [asshole].", "You ticked me off, "))[:-1]:
            self.assertEqual(slot(said), want)
        self.assertIn(slot("You [pissed] me off, [asshole]."),
                      ("You ticked me off, jerk.", "You ticked me off, idiot."))

    def test_the_ways_other_films_say_them(self):
        """Idioms the first two films never had (the hub's training list, 2026-12-29)."""
        for said, want in (
                ("They're trying to [fuck] us over.", "They're trying to mess us over."),
                ("He [fucked] me over.", "He messed me over."),
                ("Don't [fuck] this up.", "Don't mess this up."),
                ("Holy [fuck]!", "Holy cow!"),
                ("I don't give two [fucks].", "I don't give two hoots."),
                ("Zero [fucks] given.", "Zero hoots given."),
                ("Not one single [fuck].", "Not one single hoot."),
                ("Poor [fuck] never saw it coming.", "Poor fool never saw it coming."),
                ("[Fuck] knows.", "Who knows."),
                ("Get [fucked]!", "Get stuffed!"),
                ("We got [fucked] on that deal.", "We got burned on that deal."),
                ("She wants to get [fucked].", "She wants to get kissed."),
                ("Go [fuck] your mother.", "Go bother your mother."),
                ("[Jesus] [fuck].", "Jeez Louise."),
                ("Mother [fucker]!", "Mother hubbard!"),
                ("You're a good [fuck].", "You're a good kisser."),
                ("It was just a [fuck].", "It was just a fling."),
                ("He's my [fuck] buddy.", "He's my kissing buddy."),
                ("I [shit] you not.", "I kid you not."),
                ("Don't [shit] me.", "Don't kid me."),
                ("Don't [bullshit] me.", "Don't kid me."),
                ("That's [bullshit].", "That's baloney."),
                ("[Shit] happens.", "Stuff happens."),
                ("I'm up [shit] creek.", "I'm up salt creek."),
                ("I almost [shit] my pants.", "I almost wet my pants."),
                ("I [shit] myself.", "I wet myself."),
                ("I have to [shit].", "I have to go."),
                ("The dog [shit] on the rug.", "The dog went on the rug."),
                ("There's [shit] on the rug.", "There's stuff on the rug."),
                ("You little [shit].", "You little punk."),
                ("I hate this little [shit] of a car.", "I hate this little junk of a car."),
                ("Not worth a [shit].", "Not worth a hoot."),
                ("I'm [shit] out of luck.", "I'm plumb out of luck."),
                ("You're the [shit].", "You're the best."),
                ("That's the [shit].", "That's the stuff."),
                ("Stop talking [shit] about my family.", "Stop talking trash about my family."),
                ("What a load of [shit].", "What a load of baloney."),
                ("I've got a big [dick].", "I've got a big thumb."),
                ("She sucks [dick].", "She sucks eggs."),
                ("Look at those [tits].", "Look at those shoulders."),
                ("It all went [tits] up.", "It all went belly up."),
                ("Good [God].", "Good grief."),
                ("Dear [God], please help my son.", "Dear Lord, please help my son.")):
            self.assertEqual(slot(said), want)
        # A "Dick" with a capital, in the middle of a sentence, is somebody's name.
        for _name, table in LISTS:
            self.assertEqual(slot("Ask [Dick] about it.", table), "Ask Rick about it.")
        self.assertEqual(slot("[Dick] is late."), "Jerk is late.")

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
        jesus = {"Jinkies", "Jeepers", "Jiminy", "Jellybeans"}
        for said in ("[Jesus]!", "[Jesus], that hurts!", "[Jesus] that hurts!", "[Jesus] what a mess!", "[Jesus] did you see that?",
                     "[Jesus] it's cold.", "[Jesus]... Look at it.", "[Jesus], Mary and Joseph!", "[Jesus] this is bad."):
            self.assertIn(slot(said, sillyword.SILLY).split(" ")[0].strip("!,."), jesus, said)
            self.assertEqual(slot(said).split(" ")[0].strip("!,."), "Jeez", said)
        for said, silly, plain in (("[Christ], that hurts!", "Crikey, that hurts!", "Cripes, that hurts!"),
                                   ("Oh, [God], no!", "Oh, golly, no!", "Oh, gosh, no!"), ("Sweet [Christ]!", "Sweet crikey!", "Sweet cripes!"),
                                   ("Holy [fucking] [Christ]!", "Holy %s crikey!", "Holy freaking cripes!"),
                                   ("I swear to [God].", "I swear to golly.", "I swear to goodness."), ("Thank [God].", "Thank golly.", "Thank goodness."),
                                   ("But [God] I hate this.", "But golly I hate this.", "But gosh I hate this."),
                                   ("[God] is that you?", "Golly is that you?", "Gosh is that you?"),
                                   ("Dear [God]!", "Dear golly!", "Dear gosh!"),
                                   ("[Jesus] [H.] [Christ]!", "Jiminy Jumping Cricket!", "Jeez Louise!"),
                                   ("For the love of [God]!", "For the love of pancakes!", "For the love of Pete!"),
                                   ("For [Christ] sake!", "For pancakes' sake!", "For Pete's sake!"),
                                   ("For [God's] sakes.", "For goose's sakes.", "For Pete's sakes.")):
            got = slot(said, sillyword.SILLY)
            self.assertIn(got, [silly % w for w in ("fudging", "flapping", "frizzling", "flipping")] if "%s" in silly else [silly], said)
            self.assertEqual(slot(said), plain)

    def test_a_plain_exclamation(self):
        self.assertEqual(slot("[Jesus], what happened?"), "Jeez, what happened?")
        self.assertEqual(slot("[Jesus], what happened?", plainword.MILD), "Goodness, what happened?")

    def test_the_silly_word_for_jesus_is_one_of_a_list(self):
        """Decided on 2026-12-29, for wherever silly words are on: the line picks, so a voice, a subtitle and a caption of it
        agree, and two in one line are not the same."""
        silly = {"jinkies", "jeepers", "jiminy", "jellybeans"}
        lines = ["[Jesus], the %s broke the %s." % (who, what) for who in "cook guard baker pilot sailor nurse farmer doctor".split()
                 for what in "door lamp boat car roof key wall coat".split()]
        first = [slot(x, sillyword.SILLY) for x in lines]
        self.assertEqual(first, [slot(x, sillyword.SILLY) for x in lines])
        self.assertEqual(set(x.split(",")[0].lower() for x in first), silly)
        for what in "door lamp boat car roof key wall coat".split():
            a, b = slot("[Jesus], the %s! Oh, [Jesus]!" % what, sillyword.SILLY).lower().rstrip("!").split(", the %s! oh, " % what)
            self.assertTrue(a != b and {a, b} <= silly, (a, b))
        for word in silly:                          # no level mutes one of them, and no plain list has one
            self.assertIsNone(lexicon.Lexicon().match_any(word), word)
        for table in (plainword.TABLE, plainword.MILD):
            self.assertFalse(set(slot(x, table).split(",")[0].lower() for x in lines) & silly)
        self.assertEqual(slot("[Jesus] [Christ], what happened?"), "Jeez Louise, what happened?")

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
                said = slot("the [%s] thing" % word, table)
                self.assertNotIn(sillyword.OPEN, said, word)
                self.assertNotIn(word, said)

    def test_a_silly_word_fits_the_way_it_is_used(self):
        for said, want in (("[Badass] car.", "Bodacious car."), ("He's a [badass].", "He's a big cheese."),
                           ("Don't [bullshit] me.", "Don't bamboozle me."),
                           ("I have to [shit].", "I have to go potty."),
                           ("I almost [shit] my pants.", "I almost ripped my pants."),
                           ("He [pissed] his pants.", "He soaked his pants."),
                           ("Don't [piss] on my leg.", "Don't tinkle on my leg."),
                           ("She sucks [dick].", "She sucks lollipops."),
                           ("She's [batshit] crazy.", "She's totally crazy.")):
            self.assertEqual(slot(said, sillyword.SILLY), want)

    def test_with_the_picture_showing_nothing_but_the_muted_word_changes(self):
        """The rest of the line is the film's own sound: "a" is heard as "a"."""
        for _name, table in LISTS:
            for said in ("You're an [ass].", "He's an [asshole].", "That's a [goddamn] shame.",
                         "Kiss my [ass].", "I'm gonna take a [shit].", "I hate [gook] food."):
                kept = re.split(r"\[[^\]]*\]", said)
                self.assertTrue(re.match("^%s.+%s$" % tuple(re.escape(k) for k in kept),
                                         slot(said, table)), (said, slot(said, table)))
        self.assertEqual(slot("He's an [asshole]."), "He's an idiot.")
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

    def test_the_plain_words_of_g_fit_where_they_stand(self):
        for said, want in (
                ("What the [hell] is that?", "What the blazes is that?"), ("What the [fuck's] going on?", "What the blazes is going on?"),
                ("Get the [hell] out of here.", "Get the blazes out of here."), ("Get her the [hell] out of here.", "Get her the blazes out of here."),
                ("You scared the [hell] out of me.", "You scared the daylights out of me."), ("One [hell] of a night.", "One whale of a night."),
                ("It was [hell].", "It was trouble."), ("[Hell], I don't know.", "Goodness, I don't know."), ("To [hell] with it.", "To blazes with it."),
                ("[Damn] it!", "Doggone it!"), ("[Dammit]!", "Doggone it!"), ("I don't give a [damn].", "I don't give a hoot."),
                ("That's a [damn] shame.", "That's a doggone shame."), ("I'll be [damned].", "I'll be doggoned."),
                ("that [goddamn] [fucking] car", "that doggone rotten car"), ("I'm [fucking] going.", "I'm doggone going."),
                ("Oh, my [God]!", "Oh, my goodness!"), ("[Jesus] [Christ]!", "Good grief!"), ("Good [God].", "Good grief."),
                ("Kick his [ass].", "Kick his behind."), ("You're an [ass].", "You're an oaf."), ("He's a [dick].", "He's a clown."),
                ("You [bastard]!", "You scoundrel!"), ("Poor [bastard].", "Poor guy."), ("He's really [pissed].", "He's really angry."),
                ("a [pissed] cop", "a cross cop"), ("I have to [piss].", "I have to tinkle."), ("this little [shit] of a car", "this little wreck of a car"),
                ("some [crazy-ass] stuff", "some wild stuff"), ("Go [fuck] yourself.", "Go chase yourself."), ("I want to [screw] his wife.", "I want to kiss his wife.")):
            self.assertEqual(slot(said, plainword.MILD), want)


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
                        self.assertNotIn(sillyword.OPEN, said, (name, form, round_it))
                        for w in said.split():
                            self.assertIsNone(self.lx.match_any(w), (name, form, said))

    def test_a_word_nobody_listed_with_a_listed_one_inside(self):
        self.assertEqual(slot("Un[xfuckingx]", sillyword.SILLY), "Unxfudgingx")
        self.assertEqual(slot("That's [unfuckingbelievable]."), "That's unfreakingbelievable.")

    def test_a_joined_word_is_put_right_part_by_part(self):
        self.assertEqual(slot("this [fucked-up] car"), "this messed-up car")
        self.assertEqual(slot("some [crazy-ass] stuff"), "some crazy stuff")
        self.assertEqual(slot("some [crazy-ass] stuff", sillyword.SILLY), "some crazy-pants stuff")
        self.assertNotIn("bitch", slot("that [bitch-ass] fella", sillyword.SILLY))

    def test_a_clean_word_does_not_sound_like_the_one_it_stands_for(self):
        """These are spoken. "Shiitake" begins with the word itself."""
        for name, table in LISTS:
            for form in sorted(self.lx.index):
                new = slot("[%s]" % form, table).lower()
                for root in ("shi", "fuc", "cun", "nig", "bitc", "cock", "whor"):
                    self.assertNotIn(root, new.replace("machine", ""), (name, form, new))

    def test_the_line_picks_and_line_breaks_and_dashes_make_no_difference(self):
        a = sillyword.seed(marked("- We should have [fucking]\n- shotguns."))
        self.assertEqual(a, sillyword.seed("We should have fucking shotguns"))

    def test_shouted_is_still_shouted(self):
        self.assertEqual(slot("SHUT THE [FUCK] UP!"), "SHUT THE HECK UP!")


class NoneSoundsLikeTheRealOne(unittest.TestCase):
    """Decided on 2026-12-29: a clean word is no rhyme of the one it stands for, not one sound away from it, and a compound does
    not keep its first half before a second that sounds alike."""

    # What `too_close` takes for close and may stay, with why.
    USUAL = "the mild word everybody says for it"
    HALF = "the half they share is a clean word, and the other half is another one"
    ENDING = "only an ending without stress is the same"
    MAY = {"fudge": USUAL, "fudges": USUAL, "fudged": USUAL, "fudging": USUAL, "fudgin'": USUAL, "fudge's": USUAL, "for fudge's sake": USUAL, "for fudge's sakes": USUAL,
           "Jiminy Fudging Cricket": USUAL, "freaking": USUAL, "freakin'": USUAL, "freaking A": USUAL, "no freaking kidding": USUAL, "heck": USUAL,
           "hecks": USUAL, "shoot": USUAL, "gosh": USUAL, "darnedest": USUAL, "darnin'": USUAL, "peed": USUAL, "pees": USUAL, "peein'": USUAL,
           "peeing": USUAL, "jerk": "the clean half of it alone", "jerks": "the clean half of it alone",
           "chicken": "the clean half of it alone", "fatso": HALF, "funny-face": HALF, "chicken noodle": HALF, "half-baked": HALF, "boatload": HALF,
           "smarty-pants": HALF, "smarty-pantses": HALF, "smart aleck": HALF, "tightwad": HALF, "wise guy": HALF, "hard case": HALF,
           "hard cases": HALF, "mind game": HALF, "pancake houses": HALF, "roadhouses": HALF, "date for three": HALF,
           "cabooses": ENDING, "softies": ENDING, "wild parties": ENDING, "snazziest": ENDING, "loveliest": ENDING, "level best": ENDING,
           "dagnabbedest": ENDING, "pickles off": "an s against a k and an l", "pickling off": "an s against a k and an l"}

    @staticmethod
    def answers(v):
        """Every word an entry can answer, asked between many neighbours."""
        if not callable(v):
            return {v} if isinstance(v, str) else set(v or ())
        out = set()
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

    def test_the_words_that_came_instead(self):
        for text, silly, plain in (
                ("What a [motherfucker].", {"marshmallow", "muffinhead", "mothball", "meatloaf"}, {"creep", "punk", "rat"}),
                ("What a [bitch].", {"biscuit"}, {"snake", "brat"}), ("What a [cocksucker].", {"clodhopper"}, {"creep"})):
            for table, words in ((sillyword.SILLY, silly), (plainword.TABLE, plain)):
                self.assertIn(slot(text, table)[7:-1], words, text)
        for text, want in (("I [shit] my pants.", "I ripped my pants."), ("Don't [shit] your pants.", "Don't rip your pants."),
                           ("He'll [shit] his pants.", "He'll rip his pants."), ("Go to [hell].", "Go to Hackensack.")):
            self.assertEqual(slot(text, sillyword.SILLY), want)


if __name__ == "__main__":
    unittest.main()
