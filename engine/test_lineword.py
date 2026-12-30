"""What is said behind a silent black screen, worded for the level (lineword.py)."""
import unittest

import lineword

RATE = "24/1"
TIERS = ("PG-13", "PG", "G")


def moment(lo, hi, label="Sex", decision="blackout+mute", category="nudity", **more):
    return dict({"id": "m%d" % lo, "start_frame": lo * 24, "end_frame": hi * 24, "label": label,
                 "category": category, "decision": decision}, **more)


def row(at, text, secs=2.0, n=[0]):
    n[0] += 1
    return {"id": "say%04d" % n[0], "start_frame": int(at * 24),
            "end_frame": int((at + secs) * 24), "text": text}


SEX = [moment(0, 300)]
ASSAULT = [moment(0, 300, "Sexual assault")]
FIGHT = [moment(0, 300, "Graphic Violence", category="violence")]


def texts(rows, moments, tier, **settings):
    out, _info = lineword.fit(rows, moments, RATE, tier, **settings)
    return [r["text"].replace("\n", " / ") for r in out]


class SexualLines(unittest.TestCase):
    """A sexual line is reworded for the level where a plain replacement keeps the plot, and
    left out where none does. MEASURED 2026-12-28: Pulp Fiction at PG printed four."""

    ASKED = ((0, "Will you give me oral pleasure?"), (4, "Will you kiss it?"),
             (8, "But you first."), (10, "- Okay.\n- Okay."))

    def test_the_four_lines_of_pulp_fiction(self):
        rows = [row(a, t) for a, t in self.ASKED]
        self.assertEqual(texts(rows, SEX, "PG-13"), [
            "Will you make love to me?", "Will you kiss me?", "But you first.",
            "- Okay. / - Okay."])
        for tier in ("PG", "G"):
            self.assertEqual(texts(rows, SEX, tier), [
                "Will you kiss me?", "But you first.", "- Okay. / - Okay."])

    def test_a_reworded_line_says_so(self):
        out, info = lineword.fit([row(0, "Will you kiss it?"), row(5, "I love you.")], SEX,
                                 RATE, "PG")
        self.assertTrue(out[0]["reworded"])
        self.assertNotIn("reworded", out[1])
        self.assertEqual(info["reworded"], 1)

    def test_the_ladder(self):
        for said, literal, plain, soft in (
                ("I want to have sex with you.", "I want to have sex with you.",
                 "I want to make love to you.", "I want to kiss you."),
                ("Make love to me.", "Make love to me.", "Make love to me.", "Kiss me."),
                ("They were having sex.", "They were having sex.", "They were making love.",
                 "They were kissing."),
                ("Take off your dress.", "Take off your dress.", "Get ready for bed.",
                 "Get ready for bed."),
                ("I'm going to come inside you.", "I'm going to make love to you.",
                 "I'm going to make love to you.", "I'm going to kiss you."),
                ("Did he go down on you?", "Did he make love to you?", "Did he kiss you?",
                 "Did he kiss you?")):
            for tier, want in zip(TIERS, (literal, plain, soft)):
                self.assertEqual(texts([row(0, said)], SEX, tier), [want] if want else [],
                                 (tier, said))

    def test_a_line_that_carries_the_plot_is_reworded_not_dropped(self):
        """The user's order (2026-12-28): the sound behind a black screen "should still stick
        to the plot, that's the 2nd most important point, immediately behind censorship". A
        line that names an act keeps what it does in the story in the level's own words."""
        for said, literal, plain, soft in (
                ("He raped her.", "He raped her.", "He attacked her.", "He hurt her."),
                ("They were going to rape me!", "They were going to rape me!",
                 "They were going to attack me!", "They were going to hurt me!"),
                ("It was rape.", "It was rape.", "It was an attack.", "It was an attack."),
                ("He's a rapist.", "He's a rapist.", "He's an attacker.", "He's an attacker."),
                ("Did you get a blowjob?", "Did you get a kiss?", "Did you get a kiss?",
                 "Did you get a kiss?"),
                ("You make me so horny.", "You make me happy.", "You make me happy.",
                 "You make me happy."),
                ("I'm really horny.", "I'm in the mood.", "I'm in the mood.",
                 "I'm in the mood."),
                ("That turns me on.", "That turns me on.", "That makes me happy.",
                 "That makes me happy."),
                ("She was naked.", "She was naked.", "She was undressed.", "She was undressed."),
                ("Do you have a condom?", "Do you have a condom?", "Do you have protection?",
                 "Do you have protection?")):
            for tier, want in zip(TIERS, (literal, plain, soft)):
                self.assertEqual(texts([row(0, said)], SEX, tier), [want] if want else [],
                                 (tier, said))

    def test_what_hangs_on_a_line_left_out_goes_with_it(self):
        rows = [row(0, "I'm gonna come!"), row(3, "Me too."),
                row(6, "I have to tell you about the money.")]
        self.assertEqual(texts(rows, SEX, "PG"), ["I have to tell you about the money."])

    def test_love_is_not_a_thing_that_hangs_on(self):
        rows = [row(0, "I'm gonna come!"), row(3, "I love you.")]
        self.assertEqual(texts(rows, SEX, "G"), ["I love you."])

    def test_an_explicit_line_is_worded_whatever_the_scene_is_filed_under(self):
        self.assertEqual(texts([row(0, "He wanted oral sex.")], FIGHT, "PG"),
                         ["He wanted a kiss."])

    def test_words_that_only_a_sex_scene_makes_sexual_are_left_alone_elsewhere(self):
        for said in ("Touch it and you die.", "Come on, we have to go!", "Let's do it."):
            self.assertEqual(texts([row(0, said)], FIGHT, "G"), [said])

    def test_what_other_films_call_it(self):
        """The hub's training list, 2026-12-29: each of these was printed as it stands. The level
        it may be said from keeps the film's own word."""
        for said, literal, plain, soft in (
                ("I jerk off twice a day.",) + ("I goof off twice a day.",) * 3,
                ("He was jacking off.",) + ("He was goofing off.",) * 3,
                ("You jerk-off!",) + ("You jerk!",) * 3,
                ("He jizzed on the couch.",) + ("He made a mess on the couch.",) * 3,
                ("Anal sex.",) + ("A kiss.",) * 3,
                ("Don't be so anal.",) + ("Don't be so fussy.",) * 3,
                ("You need to get laid.", None, "You need to find a date.", "You need to find a date."),
                ("I got laid last night.", None, "I found a date last night.",
                 "I found a date last night."),
                ("I banged her.", None, "I slept with her.", "I kissed her."),
                ("He banged my sister.", None, "He slept with my sister.", "He kissed my sister."),
                ("He screwed my wife.", None, "He slept with my wife.", "He kissed my wife."),
                ("Are you screwing my wife?", None, "Are you sleeping with my wife?",
                 "Are you kissing my wife?"),
                ("He screwed me out of my money.", None, "He cheated me out of my money.",
                 "He cheated me out of my money."),
                ("Screw you.", None, "Forget you.", "Forget you."),
                ("Screw that.", None, "Forget that.", "Forget that."),
                ("I got screwed.", None, "I got cheated.", "I got cheated."),
                ("She got knocked up.", None, "She got pregnant.", "She got pregnant."),
                ("He knocked her up.", None, "He got her pregnant.", "He got her pregnant."),
                ("Nice boobs.", None, "Nice shoulders.", "Nice shoulders."),
                ("Show me your boobs.", None, "Show me your shoulders.", "Show me your shoulders."),
                ("Look at those knockers.", None, "Look at those shoulders.",
                 "Look at those shoulders."),
                ("She flashed her breasts.", None, "She flashed her shoulders.",
                 "She flashed her shoulders."),
                ("He pulled out his penis.", "He pulled out his private parts.",
                 "He pulled out his private parts.", "He pulled out his underwear."),
                ("He's got balls.", None, "He's got nerve.", "He's got nerve."),
                ("You've got a lot of balls.", None, "You've got a lot of nerve.",
                 "You've got a lot of nerve."),
                ("Kicked him in the balls.", None, "Kicked him where it hurts.",
                 "Kicked him where it hurts."),
                ("You're busting my balls.", None, "You're busting my chops.",
                 "You're busting my chops."),
                ("He paid for a hooker.", None, "He paid for a party girl.",
                 "He paid for a party girl."),
                ("She works as a stripper.", None, "She works as a dancer.", "She works as a dancer."),
                ("We went to a strip club.", None, "We went to a dance club.",
                 "We went to a dance club."),
                ("He watches porn.", None, "He watches bad movies.", "He watches bad movies."),
                ("I lost my virginity.", None, None, "I had my first kiss."),
                ("She's a virgin.", None, None, "She's a beginner."),
                ("He slept with my best friend.", None, None, "He went out with my best friend."),
                ("I'm sleeping with your boss.", None, None, "I'm going out with your boss."),
                ("They hooked up at a party.", None, None, "They met up at a party."),
                ("He's having an affair.", None, None, "He's seeing somebody."),
                ("Blow me.",) + ("Get lost.",) * 3,
                ("She gave him head.", "She made love to him.", "She kissed him.", "She kissed him."),
                ("She gives good head.",) + ("She gives good kisses.",) * 3,
                ("They had an orgy.",) + ("They had a wild party.",) * 3,
                ("He's queer.", "He's gay.", "He's gay.", "He's different."),
                ("Colored people sit in the back.",) + ("Black people sit in the back.",) * 3,
                ("You dumb wop.",) + ("You dumb fella.",) * 3,
                ("You guinea thief!",) + ("You thief!",) * 3,
                ("It was an erotic dance.", None, "It was a romantic dance.", "It was a romantic dance."),
                ("What a mongoloid voice.",) + ("What a silly voice.",) * 3,
                ("What are you, a mongoloid?",) + ("What are you, a ninny?",) * 3):
            for tier, want in zip(TIERS, (literal, plain, soft)):
                self.assertEqual(texts([row(0, said)], [], tier), [want or said], (tier, said))

    def test_the_ordinary_word_is_left_alone(self):
        for said in ("The balls are in the bag.", "Play ball!", "Bang the drum.", "He banged her head.",
                     "Bang on the door.", "The screw is loose.", "I need a screwdriver.",
                     "She slept with the light on.", "Luca sleeps with the fishes.",
                     "Hook up the trailer.", "Hook it up to the battery.", "Knock it off.",
                     "I'm a virgin olive oil man.", "The Virgin Mary.", "Suck it up.", "That sucks.",
                     "He blew the whistle.", "She blew me a kiss.", "They blew him away.",
                     "I got laid off.", "He laid the bricks.", "A queer feeling.",
                     "Five thousand guineas.", "Guinea pigs.", "New Guinea.", "He goes nuts.",
                     "Peanuts and nuts.", "She got ahead.", "Give him a head start.",
                     "Gave him head of the table.", "The boob tube's on.", "A colored pencil.",
                     "She wore a colored shirt.", "An Oriental rug.", "Beat off the attackers.",
                     "Whack off his head.", "Escort him out.", "Black Hawk down.", "A skinny kid.",
                     "She is the mistress of the house.", "A foreign affair.", "Tennis balls.",
                     "The rack is full.", "Jugs of water.", "Cut the crap."):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], [], tier), [said], tier)

    def test_the_act_with_somebody_named_is_the_act(self):
        """"He's -- my wife": the muted word alone is worded, on a black screen or in its own mute."""
        for said, word, plain, soft in (
                ("He's \u2014 my wife.", "fucking", "He's sleeping with my wife.",
                 "He's kissing my wife."),
                ("Did you \u2014 my sister?", "fuck", "Did you sleep with my sister?",
                 "Did you kiss my sister?"),
                ("We \u2014 all night.", "fucked", "We made love all night.", "We kissed all night."),
                ("We \u2014 in the elevator.", "fucked", "We made love in the elevator.",
                 "We kissed in the elevator."),
                ("They were \u2014 on my desk.", "fucking", "They were making love on my desk.",
                 "They were kissing on my desk."),
                ("Did you two \u2014?", "fuck", "Did you two make love?", "Did you two kiss?"),
                ("She \u2014 like an animal.", "fucks", "She makes love like an animal.",
                 "She kisses like an animal.")):
            for tier, want in (("PG-13", plain), ("PG", plain), ("G", soft)):
                r = dict(row(0, said), muted=[word])
                self.assertEqual(texts([r], [], tier), [want], tier)
                self.assertEqual(lineword.sillyword.bare(lineword.slots(r, [], tier)), want)
        # ... but an insult, a fight and a car are not.
        for said, word in (("\u2014 your mother.", "Fuck"), ("Don't \u2014 with my wife.", "fuck"),
                           ("Get your \u2014 brother.", "fucking"), ("We \u2014 up.", "fucked"),
                           ("They were \u2014 crazy.", "fucking")):
            r = dict(row(0, said), muted=[word])
            for tier in TIERS:
                self.assertNotRegex(texts([r], [], tier)[0], "love|kiss|sleep")

    def test_a_scene_that_goes_black_has_its_own(self):
        for said, want in (("I'm so wet.", "I'm so happy."), ("I never came.", "I never liked it."),
                           ("Spank me.", "Tickle me."), ("Talk dirty to me.", "Talk sweet to me."),
                           ("He slept with my best friend.", "He kissed my best friend."),
                           ("I slept with him.", "I kissed him."), ("It's hard.", "It's hard."),
                           ("Suck it up.", "Suck it up.")):
            self.assertEqual(texts([row(0, said)], SEX, "G"), [want])

    def test_the_plain_talk_of_a_couple_is_untouched(self):
        for said in ("Would you like it if I had a pot belly?", "Did you get everything?",
                     "I want you to be with me.", "One more kiss, and I'll get up.",
                     "You'd do that?", "Satisfied?", "Say it.", "Fabienne,", "No.",
                     "We're not at the finish yet, baby.", "Do me a favor.",
                     "Do you still want me to go with you?", "Forever and ever.",
                     "I'd drop it right on your face\ntill you couldn't breathe.",
                     "You didn't listen to the--", "It's...", "That's it.", "I'm here."):
            for tier in TIERS:
                out, _i = lineword.fit([row(0, said)], SEX, RATE, tier)
                self.assertEqual([r["text"] for r in out], [said], (tier, said))
                self.assertNotIn("reworded", out[0])


class UrgingAndShouts(unittest.TestCase):
    def test_urging_is_the_sound_of_the_scene_and_is_left_out(self):
        for said in ("Yeah! Yeah, baby!", "Come on!", "Don't stop!", "Oh, God, yes!",
                     "Right there.", "Harder!", "Come on, \u2014!"):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], SEX, tier), [], (tier, said))

    def test_a_yes_that_answers_a_question_stays(self):
        rows = [row(0, "Do you love me?"), row(2.5, "Yes.")]
        self.assertEqual(texts(rows, SEX, "PG"), ["Do you love me?", "Yes."])
        self.assertEqual(texts([row(0, "Yes.")], SEX, "PG"), [])

    def test_only_the_urging_goes_from_a_line_that_says_more(self):
        self.assertEqual(texts([row(0, "Yes, baby! I have to call Paul.")], SEX, "PG"),
                         ["I have to call Paul."])

    def test_a_shout_in_an_assault_is_left_out_at_every_level(self):
        for said in ("Yeah, go!", "Now, \u2014!", "Shut the \u2014 up!", "Yeah! Yeah, baby!",
                     "Help me!", "Get off me!"):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], ASSAULT, tier), [], (tier, said))

    def test_a_calm_line_of_an_assault_stays_and_g_does_not_say_who_is_held(self):
        self.assertEqual(texts([row(0, "\u2014 it, hold his arm.")], ASSAULT, "PG-13"),
                         ["Hold his arm."])
        self.assertEqual(texts([row(0, "\u2014 it, hold his arm.")], ASSAULT, "PG"),
                         ["Hold his arm."])
        self.assertEqual(texts([row(0, "\u2014 it, hold his arm.")], ASSAULT, "G"), [])
        self.assertEqual(texts([row(0, "Somebody is coming down the stairs!")], ASSAULT, "G"),
                         ["Somebody is coming down the stairs!"])

    def test_a_shout_in_a_fight_is_not_an_assaults(self):
        self.assertEqual(texts([row(0, "Get off me!")], FIGHT, "PG"), ["Get off me!"])


def told(at, text, *muted, **more):
    """A row as spoken.lines hands it over: a dash for each muted word, and what it stood for."""
    return dict(row(at, text, more.get("secs", 2.0)), muted=list(muted))


D = "\u2014"


class NothingTheStoryNeedsIsDropped(unittest.TestCase):
    """The user, 2026-12-28: the sound behind a black screen "should still stick to the plot,
    that's the 2nd most important point, immediately behind censorship". So a line loses the
    words its level can't have, never the whole of what it says."""

    def test_a_refusal_always_stays(self):
        for said in ("Stop.", "Please stop.", "Stop it.", "No.", "Not now.", "Stop!",
                     "Don't.", "Wait."):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], SEX, tier), [said], (tier, said))
        self.assertEqual(texts([row(0, "Don't stop.")], SEX, "PG"), [])

    def test_a_body_is_the_person(self):
        for said, plain in (("He touched my breasts.", "He touched me."),
                            ("Your nipples are cold.", "You are cold."),
                            ("I saw her vagina.", "I saw her.")):
            for tier in ("PG", "G"):
                self.assertEqual(texts([row(0, said)], FIGHT, tier), [plain], (tier, said))

    def test_an_explicit_word_costs_the_line_that_word_only(self):
        for said, moments, tier, want in (
                ("They found semen on the dress.", FIGHT, "PG", "They found traces on the dress."),
                ("This is about sexual harassment.", FIGHT, "G", "This is about harassment."),
                ("It was not a sexual thing.", FIGHT, "PG", "It was not a romantic thing."),
                ("She has breast cancer.", FIGHT, "G", "She has breast cancer."),
                ("Why are you naked?", SEX, "G", "Why are you undressed?"),
                ("That is the naked truth.", FIGHT, "G", "That is the naked truth."),
                ("Do you have a condom?", SEX, "G", "Do you have protection?"),
                ("We had a threesome in Paris.", SEX, "PG", "We had a date for three in Paris."),
                ("He came inside me and now I'm pregnant.", SEX, "PG",
                 "He made love to me and now I'm pregnant."),
                ("I want you inside me.", SEX, "G", "I want you with me."),
                ("Take off your dress.", SEX, "PG", "Get ready for bed."),
                ("Did you come?", SEX, "PG", "Did you like it?"),
                ("I want him to do me.", SEX, "PG", "I want him to kiss me.")):
            self.assertEqual([t.replace(" / ", " ") for t in texts([row(0, said)], moments, tier)],
                             [want], (tier, said))

    def test_plain_talk_is_not_mistaken_for_the_other_kind(self):
        for said, moments in (
                ("Spread your legs. Hands on the car.", FIGHT), ("Get your clothes.", SEX),
                ("He was right behind me.", SEX), ("Don't touch my phone.", SEX),
                ("Are they coming on Friday?", SEX), ("Come on, you two.", SEX),
                ("They met on the Sunset Strip.", SEX), ("Then the rain came on us.", FIGHT),
                ("Chicken breasts are on sale.", FIGHT)):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], moments, tier), [said], (tier, said))

    def test_undressing_somebody_in_an_assault_is_not_going_to_bed(self):
        for tier in ("PG", "G"):
            self.assertEqual(texts([row(0, "Take his pants off.")], ASSAULT, tier), [], tier)


class TheWordBehindTheDash(unittest.TestCase):
    """spoken.lines says which word each dash stood for (`muted`), so a dash that only makes a
    sentence stronger closes up, and what a line is about is known."""

    def test_below_g_the_words_are_plain_ones(self):
        for said, muted, want in (
                ("the rest of his %s life in pain" % D, ["short-ass"],
                 "the rest of his short life in pain"),
                ("That's a %s idiot." % D, ["fucking"], "That's a flipping idiot."),
                ("What the %s going on out here?" % D, ["fuck's"],
                 "What the flip's going on out here?"),
                ("This %s trying to kill me." % D, ["motherfucker's"],
                 "This rascal's trying to kill me."),
                ("Hold it right there, %s it." % D, ["goddamn"], "Hold it right there, doggone it."),
                ("Who gives a %s?" % D, ["fuck"], "Who gives a flip?"),
                ("Don't %s \"Jimmie\" me." % D, ["fucking"], "Don't flipping \"Jimmie\" me."),
                ("%s you, too!" % D, ["Fuck"], "Flip you, too!"),
                ("Stop %s with me." % D, ["fucking"], "Stop flipping with me."),
                ("I'm a %s idiot." % D, ["un-listed"], "I'm a %s idiot." % D)):
            self.assertEqual([t.replace(" / ", " ") for t in texts([told(0, said, *muted)],
                                                                   FIGHT, "PG")], [want], said)

    def test_a_swear_word_broken_off_is_still_one(self):
        """Pulp Fiction 0:54:39, which the word list does not see."""
        for tier in TIERS:
            self.assertEqual(texts([row(0, "You fu-- Look at that!")], FIGHT, tier),
                             ["You... Look at that!"])
        self.assertEqual(texts([row(0, "He does kung fu... and more.")], FIGHT, "PG"),
                         ["He does kung fu... and more."])

    def test_the_word_for_it_is_worded_for_the_level(self):
        said = told(0, "You had %s with my wife." % D, "sex")
        self.assertEqual(texts([said], FIGHT, "PG"), ["You made love to my wife."])
        self.assertEqual(texts([said], FIGHT, "G"), ["You kissed my wife."])
        # Muted at PG-13 by a switch: the word itself is never printed.
        self.assertEqual(texts([said], FIGHT, "PG-13"), ["You made love to my wife."])
        self.assertEqual(texts([told(0, "It's all about %s." % D, "sex")], FIGHT, "PG"),
                         ["It's all about romance."])

    def test_the_words_never_leave_this_module(self):
        for tier in TIERS:
            out, _i = lineword.fit([told(0, "This %s is mine." % D, "shit")], FIGHT, RATE, tier)
            self.assertNotIn("muted", out[0])

    def test_a_list_that_does_not_fit_the_dashes_is_not_trusted(self):
        self.assertEqual(texts([told(0, "This %s is mine." % D, "shit", "hell")], FIGHT, "G"),
                         ["This %s is mine." % D])


class SillyAtG(unittest.TestCase):
    """The user, 2026-12-28: "on g tier have fun with the swear word replacements, they should
    be silly words"."""

    def test_a_swear_word_is_a_silly_one(self):
        for said, muted, want in (
                ("This %s is between me, you," % D, ["shit"], "This shrimp is between me, you,"),
                ("%s!" % D, ["Fuck"], "Fudge!"),
                ("What the %s is that?" % D, ["hell"], "What the hiccup is that?"),
                ("%s it, hold this." % D, ["Goddamn"], "Googly it, hold this."),
                ("I don't give a %s." % D, ["damn"], "I don't give a dagnab."),
                ("You're an %s." % D, ["ass"], "You're an acorn."),
                ("the rest of his %s life" % D, ["short-ass"], "the rest of his short-pants life"),
                ("%s, that hurt." % D, ["Jesus Christ"], "Jiminy Cricket, that hurt."),
                ("%s, that hurt." % D, ["Christ"], "Crikey, that hurt."),
                ("%s loves you." % D, ["Jesus"], "The Lord loves you."),
                ("Oh, my %s!" % D, ["God"], "Oh, my golly!"),
                ("SHUT THE %s UP!" % D, ["FUCK"], "SHUT THE FUDGE UP!"),
                ("You %s me off." % D, ["pissed"], "You peppered me off."),
                ("Go to %s, you %s." % (D, D), ["hell", "bastard"], "Go to hiccup, you buzzard.")):
            self.assertEqual(texts([told(0, said, *muted)], FIGHT, "G"), [want], said)

    def test_what_reading_both_films_found(self):
        """Every muted line of Pulp Fiction and Drive read as G words it, 2026-12-29."""
        for said, muted, want in (
                ("I got to %s." % D, ["piss"], "I got to pepper."),
                ("This %s %s is his wife." % (D, D), ["fucked-up", "bitch"],
                 "This fudged-up biscuit is his wife."),
                ("Is it as bad as eating her %s out?" % D, ["pussy"], "Is it as bad as kissing her?"),
                ("Eating a %s out is not the same." % D, ["bitch"],
                 "Kissing somebody is not the same.")):
            self.assertEqual(texts([told(0, said, *muted)], FIGHT, "G"), [want], said)
        for said, muted, want in (
                ("I'm %s." % D, ["fucked"], "I'm fudged."),
                ("Hey, %s him, Scotty." % D, ["fuck"], "Hey, fudge him, Scotty."),
                ("Let's not start sucking each other's %s yet." % D, ["dicks"],
                 "Let's not start kissing each other yet."),
                ("One of these %s gonna make us." % D, ["gook fucker's"],
                 "One of these fudger's gonna make us."),
                ("rapist here.", [], "attacker here."),
                ("He's a rapist.", [], "He's an attacker.")):
            self.assertEqual(texts([told(0, said, *muted)], FIGHT, "G"), [want], said)
        for tier in ("PG", "PG-13"):
            self.assertEqual(texts([told(0, "He overcharged the %s out of me." % D, "shit")],
                                   FIGHT, tier), ["He overcharged the crud out of me."])
            self.assertEqual(texts([told(0, "Get the %s out of here." % D, "fuck")],
                                   FIGHT, tier), ["Get the flip out of here."])
            self.assertEqual(texts([told(0, "%s who thought so" % D, "Motherfuckers")],
                                   FIGHT, tier), ["Rascals who thought so"])
        rows = [told(0, "I said %s!" % D, "goddamn"), told(2, "%s." % D, "Goddamn"),
                told(4, "%s." % D, "Goddamn")]
        self.assertEqual(texts(rows, FIGHT, "G"), ["I said googly!", "Googly.", "Googly."])
        self.assertEqual(texts([told(0, "I don't give a %s what men find attractive." % D, "damn")],
                               FIGHT, "PG"), ["I don't give a doggone / what men find attractive."])

    def test_the_switch_picks_the_word_and_the_level_how_mild_the_line_is(self):
        """"Silly words" (plan.silly): on or off at any level, and the level's own where nobody moved it."""
        def said(text, muted, moments, tier, silly):
            r = told(0, text % D, muted)
            out = [x["text"].replace("\n", " ") for x in lineword.fit([r], moments, RATE, tier, silly=silly)[0]]
            if moments is FIGHT:                # a word alone, with the picture showing, is the same one
                self.assertEqual(out, [lineword.sillyword.bare(lineword.slots(r, [], tier, silly))])
            return out
        for tier in TIERS:
            for on, want in ((True, "What a biscuit!"), (False, "What a grouch!")):
                self.assertEqual(said("What a %s!", "bitch", FIGHT, tier, on), [want], tier)
            self.assertEqual(said("What a %s!", "bitch", FIGHT, tier, None),
                             said("What a %s!", "bitch", FIGHT, tier, tier == "G"))
            for junk in ("yes", 1, 0, "", []):          # nothing but True and False is a switch somebody moved
                self.assertEqual(said("What a %s!", "bitch", FIGHT, tier, junk), said("What a %s!", "bitch", FIGHT, tier, None))
            for on in (True, False):                    # an act is worded by the level alone
                self.assertEqual(said("I want to %s you.", "fuck", SEX, tier, on), said("I want to %s you.", "fuck", SEX, tier, None))
        self.assertEqual([said("You %s!", "asshole", FIGHT, t, False)[0] for t in ("PG", "G")], ["You oaf!", "You oaf!"])

    def test_the_wording_says_how_mild_and_the_level_which_words(self):
        """`wording` (plan.wording) is the level whose mildness counts. The word in a muted one's place stays the edition's."""
        def said(r, moments, tier, **kw):
            return [x["text"].replace("\n", " ") for x in lineword.fit([r], moments, RATE, tier, **kw)[0]]
        asked = row(0, "Will you give me oral pleasure?")
        for tier in TIERS:
            for wording in TIERS:
                self.assertEqual(said(asked, SEX, tier, wording=wording), said(asked, SEX, wording), (tier, wording))
            for nobody in (None, "", "R", 3):
                self.assertEqual(said(asked, SEX, tier, wording=nobody), said(asked, SEX, tier))
        self.assertNotEqual(said(asked, SEX, "G", wording="PG-13"), said(asked, SEX, "G"))
        for wording in TIERS:
            for tier, want in (("G", "What a biscuit!"), ("PG", "What a grouch!"), ("PG-13", "What a grouch!")):
                r = told(0, "What a %s!" % D, "bitch")
                self.assertEqual(said(r, FIGHT, tier, wording=wording), [want])
                self.assertEqual(lineword.sillyword.bare(lineword.slots(r, [], tier, wording=wording)), want)
        act = told(0, "I want to %s you." % D, "fuck")               # muted, so no wording says it as PG-13 would
        self.assertEqual(said(act, SEX, "G", wording="PG-13"), said(act, SEX, "PG"))

    def test_no_plain_word_is_one_this_edition_mutes(self):
        """`mutes` (describe.words_muted): with "Childish words" or "Mild swear words" on, PG has the plain words of G."""
        r = told(0, "You %s!" % D, "schmuck")
        for tier, mutes, silly, want in (("PG", None, None, "You chump!"), ("PG", ["strong", "childish"], None, "You sap!"),
                                         ("PG-13", ["mild"], None, "You sap!"), ("G", [], False, "You chump!"),
                                         ("G", None, False, "You sap!"), ("PG", ["strong", "god"], None, "You chump!")):
            self.assertEqual(texts([r], FIGHT, tier, silly=silly, mutes=mutes), [want], (tier, mutes))
            self.assertEqual(lineword.sillyword.bare(lineword.slots(r, [], tier, silly, mutes=mutes)), want)

    def test_only_at_g(self):
        """Below G the words are plain ones (plainword.py, and test_plainword.py)."""
        for tier in ("PG", "PG-13"):
            self.assertEqual(texts([told(0, "This %s is mine." % D, "shit")], FIGHT, tier),
                             ["This crud is mine."])
            self.assertEqual(texts([told(0, "%s!" % D, "Fuck")], FIGHT, tier), ["Flip!"])

    def test_a_slur_is_not_a_joke(self):
        self.assertEqual(texts([told(0, "Who is that %s?" % D, "nigger")], FIGHT, "G"),
                         ["Who is that fella?"])
        self.assertEqual(texts([told(0, "I hate %s food." % D, "gook")], FIGHT, "G"),
                         ["I hate food."])

    def test_a_silly_word_never_stands_in_for_a_sexual_one(self):
        self.assertEqual(texts([told(0, "I want to %s you." % D, "fuck")], SEX, "G"),
                         ["I want to kiss you."])
        self.assertEqual(texts([told(0, "I want to %s you." % D, "fuck")], SEX, "PG"),
                         ["I want to make love to you."])
        self.assertEqual(texts([told(0, "Suck my %s." % D, "dick")], SEX, "G"), ["Kiss me."])
        self.assertEqual(texts([told(0, "Suck my %s." % D, "dick")], FIGHT, "G"), ["Get lost."])
        self.assertEqual(texts([told(0, "He %s her." % D, "fucked")], FIGHT, "G"),
                         ["He messed with her."])
        for said, muted in (("%s!" % D, "Fuck"), ("Oh, %s." % D, "God"), ("%s me!" % D, "Fuck")):
            self.assertEqual(texts([told(0, said, muted)], SEX, "G"), [], said)

    def test_nor_where_silly_words_are_on_above_g(self):
        for tier in TIERS:
            for said, muted, want in (("What'd he do, %s her?" % D, "fuck", "What'd he do, mess with her?"),
                                      ("She %s him." % D, "fucked", "She messed with him.")):
                r = told(0, said, muted)
                self.assertEqual(texts([r], FIGHT, tier, silly=True), [want], tier)
                self.assertEqual(lineword.sillyword.bare(lineword.slots(r, [], tier, True)), want, tier)

    def test_an_assaults_shouts_are_not_made_funny(self):
        for said, muted in (("Come on, %s!" % D, "motherfucker"), ("%s!" % D, "Fuck")):
            self.assertEqual(texts([told(0, said, muted)], ASSAULT, "G"), [], said)

    def test_the_same_line_has_the_same_word_every_time(self):
        """A caption and a voice must agree, and a voice that was good stays good when another
        filter is switched: the word comes from the line, never from what came before it."""
        fight = [moment(0, 3000, "Graphic Violence", category="violence")]
        lines = ["Where is the %s money?" % D, "Not one %s finger." % D, "A %s phone." % D,
                 "I'm %s going." % D, "We should have %s shotguns." % D, "The foot %s master." % D]
        together = texts([told(20 * i, l, "fucking") for i, l in enumerate(lines)], fight, "G")
        alone = [texts([told(500, l, "fucking")], fight, "G")[0] for l in lines]
        self.assertEqual(together, alone)
        self.assertTrue(all("fudging" in t for t in together), together)

    def test_a_word_said_twice_in_a_line_is_the_same_word(self):
        got = texts([told(0, "%s %s!" % (D, D), "Shit", "shit")], FIGHT, "G")
        self.assertEqual(got, ["Shrimp shrimp!"])

    def test_god_spoken_of_in_earnest_is_no_joke_and_no_gosh(self):
        """Pulp Fiction's miracle, which its plot turns on: "Golly came down from heaven"."""
        for tier in TIERS:
            for said, want in (("That means that %s came down from heaven." % D,
                                "That means that the Lord came down from heaven."),
                               ("An act of %s." % D, "An act of the Lord.")):
                self.assertEqual([t.replace(" / ", " ") for t in
                                  texts([told(0, said, "God")], FIGHT, tier)], [want])

    def test_every_word_our_list_mutes_at_g_has_one(self):
        import lexicon
        lx = lexicon.Lexicon()
        for form in sorted(lx.index):
            got = lineword.fit([told(0, "Look at that %s, Paul." % D, form)], FIGHT, RATE, "G")[0]
            self.assertNotIn(D, got[0]["text"], form)
            for w in lineword._words(got[0]["text"]):
                self.assertIsNone(lx.match_any(w), (form, got[0]["text"]))


class FromVidAngelsOwnTagToTheLine(unittest.TestCase):
    """The assault's label is VidAngel's leaf 40 with violence marked inside it. The tests above
    write the label themselves; this one starts where a film does (the hub, 2026-12-29)."""

    def test_a_real_leaf_40_tag_words_the_line(self):
        import vidalign
        import vidangel
        av = "audiovisual"
        def tag(n, leaf, a, b, root):
            return {"id": n, "tag_id": n, "leaf_id": leaf, "leaf": "", "root": root, "type": av,
                    "start": float(a), "end": float(b), "mapped_to": "nudity"}
        # Pulp Fiction's own, at VidAngel's times (preview 1033, 2026-12-28).
        tags = [tag(5215693, 40, 6138, 6204, "Sex"),
                dict(tag(5215340, 15, 6198, 6216, "Graphic Violence"), leaf="Graphic Violence",
                     mapped_to="violence")]
        vidangel._mark_assaults(tags)
        join = {"tags": tags, "matched": True, "verdict": "fits",
                "fit": {"offset": -0.675, "scale": 1.0, "confidence": 0.75, "reasons": []}}
        cards = [dict(s, decision="blackout+mute")
                 for s in vidalign.visual_seeds(join, RATE, 9260.0)]
        self.assertIn(vidangel.ASSAULT_LABEL, [c["label"] for c in cards])
        rows = [row(6145, "Hold his arm."), row(6160, "Yeah, go!")]
        self.assertEqual(texts(rows, cards, "PG"), ["Hold his arm."])
        self.assertEqual(texts(rows, cards, "G"), [])


class WhatVidAngelMutesForWhatIsSaid(unittest.TestCase):
    """A sound-only tag under a scene heading is a LINE VidAngel takes, not a noise. MEASURED
    2026-12-28 on Pulp Fiction: 1:40:36 and 1:41:30 were muted and printed."""

    MARKED = [moment(0, 300, "Sexual content", "blackout"),
              moment(0, 8, "Sex", "mute", "language",
                     vidangel={"sound_only": True, "slot": True})]

    def test_it_is_reworded_or_left_out_at_every_level(self):
        for tier in TIERS:
            self.assertEqual(texts([row(1, "Which one of 'em you want to do first?")],
                                   self.MARKED, tier), ["Which one of 'em you want first?"])
            self.assertEqual(texts([row(1, "You want to do it in here?"),
                                    row(4, "No. Let's do it back there\nin the old room.")],
                                   self.MARKED, tier), ["No."])
            self.assertEqual(texts([row(1, "I bet he squeals.")], self.MARKED, tier), [])

    def test_the_lines_round_the_one_it_is_about_stay(self):
        """Pulp Fiction 1:48:10: one word of a deal is what VidAngel marks, and its slot is
        wide enough to take the whole deal (user-dictated 2026-12-28: the sound keeps to the
        plot, right behind censorship)."""
        deal = [row(0, "It ends with you, me and"), row(2.5, "the rapist here."),
                row(5, "It ain't nobody else's business.")]
        for tier in TIERS:
            self.assertEqual(texts(deal, self.MARKED, tier),
                             ["It ends with you, me and", "the attacker here.",
                              "It ain't nobody else's business."])

    def test_a_line_left_out_for_it_is_found_as_well(self):
        for tier in TIERS:
            self.assertEqual(texts([row(1, "Take off your dress."), row(4, "Two, you leave town.")],
                                   self.MARKED, tier), ["Two, you leave town."])

    def test_with_nothing_found_in_any_of_them_none_is_shown(self):
        for tier in TIERS:
            self.assertEqual(texts([row(0, "I bet he squeals."), row(3, "Read here.")],
                                   self.MARKED, tier), [])         # test_cleartalk.py has the rest

    def test_a_line_found_under_one_tag_does_not_clear_another(self):
        two = self.MARKED + [dict(self.MARKED[1], id="m9", start_frame=20 * 24, end_frame=30 * 24)]
        self.assertEqual(texts([row(2, "The rapist here."), row(22, "I bet he squeals.")], two,
                               "PG"), ["The attacker here."])

    def test_a_line_after_it_is_the_films_own(self):
        self.assertEqual(texts([row(20, "I bet he squeals.")], self.MARKED, "PG"),
                         ["I bet he squeals."])

    def test_a_sound_only_tag_under_violence_takes_a_noise_and_the_lines_stay(self):
        """The user's rule for a black screen with its sound off is that its lines are shown;
        only under Sex is the line itself what VidAngel marks."""
        shot = [dict(self.MARKED[1], label="Graphic Violence")]
        self.assertEqual(texts([row(1, "Read here.")], shot, "PG"), ["Read here."])

    def test_a_sound_only_tag_that_is_switched_off_takes_nothing(self):
        off = [dict(self.MARKED[1], decision="doesnt_count")]
        self.assertEqual(texts([row(1, "I bet he squeals.")], off, "PG"), ["I bet he squeals."])


class Dashes(unittest.TestCase):
    """A dash whose word nobody told us (no "muted") stays a dash, or closes up where grammar alone
    does it."""

    def test_the_gap_is_closed_where_grammar_does_it(self):
        for said, want in (
                ("Shut the \u2014 up!", "Shut up!"),
                ("Come on, \u2014!", "Come on!"),
                ("I don't give a \u2014\nwhat men find attractive.",
                 "I don't care what men find attractive."),
                ("He doesn't give a \u2014 about you.", "He doesn't care about you."),
                ("normal hips, normal \u2014,", "normal hips,"),
                ("What the \u2014 is going on?", "What is going on?"),
                ("What the \u2014?", "What?"),
                ("\u2014 it, hold his arm.", "Hold his arm."),
                ("\u2014, that hurt.", "That hurt.")):
            for tier in TIERS:
                out, _i = lineword.fit([row(0, said)], FIGHT, RATE, tier)
                self.assertEqual([r["text"].replace("\n", " ") for r in out], [want], said)
                self.assertTrue(out[0]["reworded"])
                self.assertNotIn("masked", out[0])

    def test_a_dash_that_stays_is_said_to_be_there(self):
        out, info = lineword.fit([row(0, "But on a woman, a pot belly is very \u2014.")], SEX,
                                 RATE, "PG")
        self.assertEqual(out[0]["text"], "But on a woman, a pot belly is very \u2014.")
        self.assertTrue(out[0]["masked"])
        self.assertNotIn("reworded", out[0])
        self.assertEqual(info["masked"], 1)

    def test_our_own_lists_word_for_it_is_read_from_the_scene(self):
        """The list hides "sex" before a line gets here. In a sexual scene, "have (dash) with
        somebody" is that word and no other, so it is worded like the word itself."""
        for said, want in (
                ("Will you have \u2014 with me?",
                 ("Will you make love to me?", "Will you make love to me?", "Will you kiss me?")),
                ("You're having \u2014 with him?",
                 ("You're making love to him?", "You're making love to him?",
                  "You're kissing him?")),
                ("I had \u2014 with her.",
                 ("I made love to her.", "I made love to her.", "I kissed her."))):
            for tier, line in zip(TIERS, want):
                self.assertEqual(texts([row(0, said)], SEX, tier), [line])
        self.assertEqual(texts([row(0, "I have \u2014 with me.")], FIGHT, "PG"),
                         ["I have \u2014 with me."], "anywhere else it may be any word")

    def test_nothing_left_is_nothing_shown(self):
        self.assertEqual(texts([row(0, "\u2014 it!")], FIGHT, "PG"), [])


class Rows(unittest.TestCase):
    def test_two_speakers_one_left(self):
        self.assertEqual(texts([row(0, "- I'm gonna come!\n- Paul is waiting for us.")],
                               SEX, "PG"), ["Paul is waiting for us."])

    def test_a_reworded_line_is_still_two_lines_at_most(self):
        said = "I have never in my life wanted to\nhave sex with anybody as much as you, Paul."
        for tier in TIERS:
            for r in lineword.fit([row(0, said)], SEX, RATE, tier)[0]:
                self.assertLessEqual(len(r["text"].split("\n")), 2)

    def test_the_times_never_move_and_the_rows_handed_in_are_not_changed(self):
        rows = [row(3, "Will you kiss it?")]
        before = dict(rows[0])
        out, _i = lineword.fit(rows, SEX, RATE, "G")
        self.assertEqual(rows[0], before)
        self.assertEqual((out[0]["id"], out[0]["start_frame"], out[0]["end_frame"]),
                         (before["id"], before["start_frame"], before["end_frame"]))

    def test_a_curly_apostrophe_is_an_apostrophe(self):
        """Films' subtitles have either. With the curly one "I'm coming!" stood on a black, silent screen."""
        for said, muted in (("I'm coming!", None), ("I'm cumming.", None), ("They're \u2014.", ["fucking"]),
                            ("You don't suck each other's \u2014.", ["cock"]), ("Let's hook up.", None), ("Isn't he here?", None)):
            for moments in (SEX, []):
                for tier in TIERS:
                    want = texts([dict(row(0, said), muted=muted)], moments, tier)
                    got = texts([dict(row(0, said.replace("'", "\u2019")), muted=muted)], moments, tier)
                    self.assertEqual([t.replace("\u2019", "'") for t in got], want, said)
        for said, word in (("They're \u2014.", "fucking"), ("What the \u2014's he doing?", "hell")):
            one, other = (lineword.slots(dict(row(0, s), muted=[word]), [], "G") for s in (said, said.replace("'", "\u2019")))
            self.assertEqual(one, other)

    def test_a_line_left_alone_keeps_its_own_apostrophe(self):
        self.assertEqual(texts([row(0, "It\u2019s late.")], SEX, "G"), ["It\u2019s late."])

    def test_nothing_in_nothing_out(self):
        self.assertEqual(lineword.fit([], SEX, RATE, "G")[0], [])
        self.assertEqual(lineword.fit(None, None, RATE, None)[0], [])


class OneTableForBoth(unittest.TestCase):
    """What a subtitle of a level does not say is not said there either."""

    def said(self, line):
        words = line.split()
        return [(" ".join(words[a:b + 1]), severity) for a, b, severity in lineword.unsaid(words)]

    def test_what_no_subtitle_says_has_its_place_and_how_strong_it_is(self):
        for line, want in (("Mabel was naked in the garden.", [("naked", 2)]), ("It was sperm, not milk.", [("sperm,", 2)]), ("Late. He had an erection. So what?", [("erection.", 3)]),
                           ("She is a virgin and proud.", [("virgin", 1)]), ("You turn me on, Mabel.", [("turn", 2), ("on,", 2)]), ("Nude? \u201cNaked!\u201d", [("Nude?", 2), ("\u201cNaked!\u201d", 2)])):
            self.assertEqual(self.said(line), want, line)

    def test_an_innocent_line_has_none(self):
        for line in ("It's the naked truth.", "A sperm whale swam by.", "Mabel isn\u2019t here. Is she?", "", "5, 6, 7."):
            self.assertEqual(self.said(line), [], line)
        self.assertEqual(lineword.unsaid(None), [])

    def test_it_agrees_with_what_the_subtitle_shows(self):
        for tier, least in (("G", 1), ("PG", 2), ("PG-13", 3)):
            for word in ("naked", "sperm", "erection", "virgins", "rapist", "stripper", "horny", "garden", "kiss"):
                line = "We saw the %s there." % word
                shown = texts([row(0, line)], [], tier, heard=True)
                self.assertEqual(shown != [line], any(s >= least for _a, _b, s in lineword.unsaid(line.split())), (tier, word))

    def test_the_voice_says_the_subtitles_word(self):
        for tier in ("G", "PG"):
            for word in ("naked", "sperm", "condoms", "molested", "nipples", "masturbating", "molester"):
                r = dict(row(0, "Mabel said %s to them." % D), muted=[word])
                self.assertEqual([lineword.sillyword.bare(lineword.slots(r, [], tier))], texts([r], [], tier, heard=True), (tier, word))


class Clumsy(unittest.TestCase):
    """Lines that came out crooked in a whole film (2026-12-30)."""

    def shown(self, line, *muted, tier="G"):
        return texts([dict(row(0, line), muted=list(muted))], [], tier, heard=True)

    def test_all_of_nothing_is_nothing(self):
        for word in ("sod", "bugger", "fuck"):
            for tier in ("G", "PG", "PG-13"):
                self.assertEqual(self.shown("It means %s all, Mabel." % D, word, tier=tier), ["It means nothing at all, Mabel."])
                r = dict(row(0, "It means %s all." % D), muted=[word])
                self.assertEqual(lineword.sillyword.bare(lineword.slots(r, [], tier)), "It means nothing at all.")
        self.assertEqual(self.shown("%s all of you!" % D, "sod"), ["Bother all of you!"])
        self.assertEqual(self.shown("%s it." % D, "sod"), ["Bother it."])
        self.assertEqual(self.shown("You silly %s." % D, "sod"), ["You silly fella."])

    def test_no_word_has_two_articles(self):
        for line, want in (("No blow job, then.", "No kiss, then."), ("My orgasm was late.", "My good time was late."), ("Mabel's erection.", "Mabel's crush."), ("It's an orgasm.", "It's a good time."),
                           ("Her orgasm.", "Her good time.")):
            self.assertEqual(self.shown(line), [want])

    def test_nothing_begins_behind_a_number(self):
        self.assertEqual(self.shown("4, dinner. 5, blow job."), ["4, dinner. 5, a kiss."])

    def test_he_is_sworn_by_with_a_word_before_him(self):
        self.assertEqual(self.shown("My arsing %s in a box!" % D, "God"), ["My arsing Lord in a box!"])
        self.assertEqual(self.shown("My %s %s in a box!" % (D, D), "arsing", "God"), ["My blooming Lord in a box!"])
        self.assertEqual(self.shown("Stop %s about." % D, "arsing"), ["Stop goofing about."])


if __name__ == "__main__":
    unittest.main()
