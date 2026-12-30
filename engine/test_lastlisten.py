#!/usr/bin/python3
"""The last listen's judging, on what whisper really wrote of Pulp Fiction's and Drive's muted sound
(2026-12-29): the words that could still be heard, and the ones it only thought it heard."""
import json
import os
import shutil
import tempfile
import unittest

import lastlisten
import lexicon
import segmap

LX = lexicon.Lexicon()
RATE = "24000/1001"


def word(text, a, b, **more):
    return dict({"text": text, "start_cs": a * 100.0, "end_cs": b * 100.0, "prob": 0.5}, **more)


def placed(text, a, b):
    return word(text, a, b, placed=True, mark_cs=b * 100.0)


class JudgeTests(unittest.TestCase):
    def judge(self, heard, mutes=(), made=(), known=(), tier="PG", **more):
        return lastlisten.judge(heard, mutes, made, known, more.pop("moments", ()), RATE, LX, tier, **more)

    def spans(self, answer):
        r = 24000 / 1001.0
        return [(m["text"], round(m["start_frame"] / r, 1), round(m["end_frame"] / r, 1)) for m in answer["mute"]]

    def test_a_word_beside_its_mute_is_muted_where_the_film_says_it(self):
        """0:12:12.8 of Pulp Fiction: whisper heard the "Fuck" 1.45 s long, most of it in the mute
        of the one before. The film's own word is 0.22 s, and the mute goes round that."""
        got = self.judge([word("Fuck", 732.78, 734.23), word("you.", 734.23, 734.5)],
                         mutes=[(731.06, 733.82)], known=[placed("fuck", 733.82, 734.04)])
        self.assertEqual(self.spans(got), [("Fuck", 733.6, 734.3)])
        self.assertFalse(got["mute"][0]["last_listen"]["doubtful"])
        self.assertEqual((got["heard"], got["inside"]), (1, 0))

    def test_a_word_only_thought_of_in_a_silence_is_none(self):
        """0:21:19.9: "when all the [silence] is over and done". It writes the word that would go
        there, and the film's own is silent from its first letter to its last."""
        got = self.judge([word("shit", 1279.86, 1280.13)], mutes=[(1279.68, 1280.33)],
                         known=[placed("shit", 1279.88, 1280.08)])
        self.assertEqual((got["mute"], got["again"], got["heard"], got["inside"]), ([], [], 1, 1))
        # Another word than the one that was muted (1:56:04, "shit" for "god").
        got = self.judge([word("shit", 6964.02, 6964.45)], mutes=[(6964.0, 6964.46)],
                         known=[placed("god", 6964.16, 6964.4)])
        self.assertEqual((got["mute"], got["inside"]), ([], 1))
        # The same word, loosely timed: 0.27 s of it before its mute (1:14:38 of Drive).
        got = self.judge([word("fuck", 4478.04, 4478.63)], mutes=[(4478.31, 4478.93)],
                         known=[placed("Fuck", 4478.52, 4478.66)])
        self.assertEqual((got["mute"], got["inside"]), ([], 1))
        # Nothing of the film's list is known there, but all of it is silent: a scene, a whole slot.
        got = self.judge([word("fuck", 100.0, 100.4)], mutes=[(90.0, 110.0)])
        self.assertEqual((got["mute"], got["inside"]), ([], 1))

    def test_a_silent_word_explains_no_other_one_that_runs_out_of_its_mute(self):
        """1:55:42 of Pulp Fiction, "- Jesus Christ. - Don't blaspheme. - Goddamn it.": the first
        listen wrote "I said" for the last of them, and its mute, a guess from the caption, came
        half a second early. The silent "Christ" is no reason to let the "god" stand."""
        known = [placed("Jesus", 6940.3, 6940.66), placed("Christ", 6940.8, 6941.08), word("I", 6941.8, 6942.69)]
        mutes = [(6940.1, 6941.35), (6941.43, 6942.06)]
        for heard in (word("god", 6940.98, 6942.33), placed("god", 6942.06, 6942.22)):
            got = self.judge([heard], mutes=mutes, known=known)
            self.assertEqual((len(got["mute"]), got["inside"]), (1, 0))
            _text, a, b = self.spans(got)[0]
            self.assertTrue(a <= 6941.9 and b >= 6942.4, (a, b))
        # The first listen wrote other words there. The caption has it, so it is no mishearing.
        cues = [{"track": "s3", "text": "-Goddamn it. -I said don't do that.", "start_cs": 694197, "end_cs": 694339}]
        for lines, doubtful in ((cues, False), ([dict(cues[0], text="I said don't do that.")], True), ((), True)):
            got = self.judge([heard], mutes=mutes, known=known + [word("said", 6942.0, 6942.5)], cues=lines)
            self.assertEqual(got["mute"][0]["last_listen"]["doubtful"], doubtful, lines)
        # Nor the same word, where most of what was heard is outside.
        got = self.judge([word("fuck", 10.5, 10.9)], mutes=[(9.8, 10.6)], known=[placed("fuck", 10.0, 10.2)])
        self.assertEqual(len(got["mute"]), 1)

    def test_a_card_that_is_shaped_again_keeps_what_the_last_listen_said(self):
        card = self.judge([word("shit", 10.0, 10.4)])["mute"][0]
        self.assertEqual(segmap.shape_moment("m1", card).get("last_listen"), card["last_listen"])

    def test_one_silent_word_explains_one_word_heard(self):
        """2:00:19.7: "Fuck my shit up". Both are heard, one of them is silent."""
        heard = [word("Fuck", 7219.74, 7220.18), word("my", 7220.18, 7220.24), word("shit", 7220.24, 7220.4)]
        got = self.judge(heard, mutes=[(7218.84, 7220.3)],
                         known=[placed("fuck", 7220.02, 7220.18), placed("shit", 7220.32, 7220.42)])
        self.assertEqual([t for t, _a, _b in self.spans(got)], ["shit"])
        got = self.judge([word("fuck", 10.0, 10.2), word("fuck", 10.6, 10.8)], mutes=[(9.8, 10.4)],
                         known=[placed("fuck", 10.0, 10.2)])
        self.assertEqual(self.spans(got), [("fuck", 10.5, 10.9)])

    def test_a_word_the_first_listen_missed_is_muted_as_it_was_heard(self):
        got = self.judge([word("a", 10.0, 10.1), placed("fucking", 10.2, 10.5)],
                         known=[word("a", 10.0, 10.1), word("flicking", 10.2, 10.5)])
        self.assertEqual(self.spans(got), [("fucking", 10.0, 10.8)])
        card = got["mute"][0]
        self.assertEqual((card["category"], card["sources"], card["decision"], card["decision_source"]),
                         ("language", ["last listen"], "mute", "last listen"))
        # The first listen wrote another word there, so nobody knows that this one is said.
        self.assertEqual(card["last_listen"], {"round": 1, "at": 10.2, "first": "flicking", "doubtful": True, "still": False,
                                               "lone": True})
        self.assertIn("peak_frame", card)

    def test_a_find_is_lone_when_neither_the_first_pass_nor_the_caption_has_a_listed_word_there(self):
        """Drive 1:26:33.84: "God." in a door's alarm, where the first pass had nothing at all."""
        heard = [word("God.", 10.0, 10.4)]
        cue = lambda text: [{"track": "s3", "text": text, "start_cs": 950, "end_cs": 1100}]
        for known, cues, lone in (((), (), True), ([word("odd", 10.0, 10.4)], cue("How odd."), True),
                                  ([word("Oh,", 9.8, 10.1), word("Christ", 10.1, 10.5)], (), False), ((), cue("My God."), False)):
            got = self.judge(heard, known=known, cues=cues, tier="G")
            self.assertEqual([m["last_listen"]["lone"] for m in got["mute"]], [lone], (known, cues))

    def test_the_loose_time_of_a_silent_word_is_no_proof_that_it_is_silent(self):
        """1:25:29.8 of Drive: the first listen could not place the word, so the mute stands on a
        guess, and it is heard from 0.18 s before it. Unsure is muted."""
        got = self.judge([word("fuck?", 5129.82, 5130.58)], mutes=[(5130.0, 5130.45)],
                         known=[word("fuck", 5130.08, 5130.33)])
        self.assertEqual(len(got["mute"]), 1)
        a, b = self.spans(got)[0][1:]
        self.assertTrue(a <= 5129.8 and b >= 5130.6)

    def test_a_word_measured_outside_the_mutes_is_heard_whatever_is_silent_near_it(self):
        got = self.judge([placed("fuck", 10.6, 10.8)], mutes=[(9.8, 10.4)], known=[placed("fuck", 10.0, 10.2)])
        self.assertEqual(self.spans(got), [("fuck", 10.4, 11.1)])

    def test_only_the_levels_own_words_count(self):
        heard = [word("hell", 5.0, 5.3)]
        self.assertEqual(self.judge(heard, tier="PG")["heard"], 0)
        self.assertEqual(len(self.judge(heard, tier="G")["mute"]), 1)
        # A prayer stays one, and so does a word he chose to keep.
        self.assertEqual(self.judge([word("God", 5.0, 5.3), word("bless", 5.3, 5.6), word("you", 5.6, 5.8)],
                                    tier="G")["mute"], [])
        kept = {"category": "language", "label": "profanity", "text": "shit", "severity": 2, "decision": "doesnt_count",
                "start_frame": int(5.0 * 24), "end_frame": int(5.4 * 24)}
        got = self.judge([word("shit", 5.0, 5.3), word("shit", 9.0, 9.3)], moments=[kept])
        self.assertEqual(([m["text"] for m in got["mute"]], got["kept"]), (["shit"], 1))
        self.assertGreater(got["mute"][0]["start_frame"], 200)
        plan = {"groups": {}}
        self.assertEqual(len(self.judge([word("shit", 5.0, 5.3)], plan=plan)["mute"]), 1)

    def test_a_made_voice_that_sounds_like_the_word_is_made_again_then_left_out(self):
        made = [{"id": "w0003", "start": 10.0, "end": 10.6, "text": "fudge"}]
        heard = [word("the", 9.7, 9.9), word("fuck", 10.1, 10.4)]
        got = self.judge(heard, mutes=[(10.0, 10.6)], made=made, known=[placed("fuck", 10.2, 10.4)])
        self.assertEqual(got["again"], [{"id": "w0003", "text": "fudge", "heard": "fuck", "at": 10.1, "drop": False}])
        self.assertEqual((got["mute"], got["inside"]), ([], 0))
        got = self.judge(heard, mutes=[(10.0, 10.6)], made=made, known=[placed("fuck", 10.2, 10.4)], round=2)
        self.assertTrue(got["again"][0]["drop"])
        # Half of the film's own word stands beside the voice: that is muted as well.
        got = self.judge(heard, mutes=[(10.0, 10.6)], made=made, known=[placed("fuck", 9.9, 10.1)])
        self.assertEqual((len(got["again"]), self.spans(got)), (1, [("fuck", 9.7, 10.4)]))
        # The voice says the line of another word near it: no business of the word beside it.
        got = self.judge([placed("fuck", 11.0, 11.2)], mutes=[(10.0, 10.6)], made=made)
        self.assertEqual((got["again"], len(got["mute"])), ([], 1))

    def test_garbage(self):
        for heard in (None, [], [{}], [{"text": None}], [{"text": "fuck"}], ["fuck"], [{"text": "fuck", "start_cs": "x", "end_cs": 3}]):
            got = lastlisten.judge(heard, None, None, None, None, RATE, LX, "PG")
            self.assertEqual((got["mute"], got["again"]), ([], []))


class RoundTests(unittest.TestCase):
    CUTS = [[0, 2000], [2000, 4500], [4500, 6000]]

    def test_only_the_changed_places_are_heard_again(self):
        answer = {"mute": [{"start_frame": 24 * 25, "end_frame": 24 * 26}], "again": []}
        self.assertEqual(lastlisten.places(answer, self.CUTS, RATE), [[2000, 4500]])
        answer = {"mute": [], "again": [{"id": "x", "at": 44.9}]}           # it may reach over the cut
        self.assertEqual(lastlisten.places(answer, self.CUTS, RATE), [[2000, 4500], [4500, 6000]])
        self.assertEqual(lastlisten.places({"mute": [], "again": []}, self.CUTS, RATE), [])

    def test_what_happens_next(self):
        clean = {"mute": [], "again": [], "round": 1}
        found = dict(clean, mute=[{"start_frame": 45386, "end_frame": 45400, "text": "pussy",
                                   "last_listen": {"at": 1893.2}}])
        self.assertEqual(lastlisten.verdict(clean), ("clean", ""))
        self.assertEqual(lastlisten.verdict(found)[0], "again")
        self.assertEqual(lastlisten.verdict(dict(found, round=2))[0], "again")
        # Found for the first time in the third hearing: muted, and that place heard once more.
        self.assertEqual(lastlisten.verdict(dict(found, round=3))[0], "again")
        voice = dict(clean, again=[{"heard": "fuck", "at": 9.0, "drop": True}])
        self.assertEqual(lastlisten.verdict(dict(voice, round=3))[0], "again")      # that voice is left out
        still = dict(found, mute=[dict(found["mute"][0], last_listen={"at": 1893.2, "still": True})])
        self.assertEqual(lastlisten.verdict(dict(still, round=2))[0], "again")
        for never_ends in (found, voice):
            self.assertEqual(lastlisten.verdict(dict(never_ends, round=lastlisten.LAST_ROUND))[0], "stop")
        what, why = lastlisten.verdict(dict(still, round=3))
        self.assertEqual(what, "stop")
        self.assertIn("made again 2 times", why)
        self.assertIn("0:31:33", why)
        self.assertIn("p*ssy", why)
        self.assertNotIn("pussy", why)

    def test_the_words_found_explain_themselves_in_the_next_round(self):
        """What was muted is silent, and whisper goes on thinking of the word that was there."""
        heard = [word("the", 9.8, 10.0), word("fuck", 10.0, 10.2)]
        one = lastlisten.judge(heard, [], [], [], [], RATE, LX, "PG")
        r = 24000 / 1001.0
        mutes = [(m["start_frame"] / r, m["end_frame"] / r) for m in one["mute"]]
        two = lastlisten.judge([word("fuck", 9.9, 10.5)], mutes, [], one["known"], one["mute"], RATE, LX, "PG", round=2)
        self.assertEqual((two["mute"], two["inside"], two["round"]), ([], 1, 2))

    def test_a_place_that_goes_on_saying_it_is_told_from_a_new_one(self):
        """Only the first is a reason to stop a film: one more hearing finds a word now and then that the
        ones before missed."""
        def turn(heard, before, n):
            return lastlisten.judge(heard, [], [], before["known"] if before else [], [], RATE, LX, "PG", round=n)

        def still(answer):
            return [m["last_listen"]["still"] for m in answer["mute"]]
        one = turn([word("fuck", 10.0, 10.3)], None, 1)
        self.assertEqual(still(one), [False])
        two = turn([word("fucking", 10.4, 10.7)], one, 2)
        self.assertEqual(still(two), [True])
        self.assertEqual(still(turn([word("fuck", 14.0, 14.3)], one, 2)), [False])          # another place
        self.assertEqual(still(turn([word("shit", 10.4, 10.7)], one, 2)), [False])          # another word
        # A word the first pass knew was never one the last listen muted.
        first = lastlisten.judge([word("fuck", 10.0, 10.3)], [], [], [placed("fuck", 10.0, 10.3)], [], RATE, LX, "PG")
        self.assertEqual(still(first), [False])
        self.assertEqual(lastlisten.verdict(turn([word("fuck", 14.0, 14.3)], two, 3))[0], "again")
        self.assertEqual(lastlisten.verdict(turn([word("fuck", 10.0, 10.3)], two, 3))[0], "stop")

    def test_the_line_of_the_report(self):
        self.assertEqual(lastlisten.line([{"heard": 5, "inside": 5, "kept": 0, "mute": [], "again": [], "words": 14839}]),
                         "heard once more, 14,839 words: no listed word left")
        self.assertEqual(lastlisten.line([
            {"heard": 9, "inside": 6, "kept": 0, "mute": [1, 2], "again": [1], "words": 14839},
            {"heard": 2, "inside": 2, "kept": 0, "mute": [], "again": [], "words": 90}]),
            "heard once more, 14,839 words: 2 more word(s) muted, 1 voice(s) made again; no listed word left")
        self.assertEqual(lastlisten.line([]), "")


class ImaginedTests(unittest.TestCase):
    """What only one hearing has, in the sound's own short cuts."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.asked = []

    def imagined(self, says, at=((100.0, "God."), ), pulls=True, why="heard"):
        def hear_cuts(wav, cuts, prefix, abort=None):
            self.asked.append((wav, cuts))
            open(prefix + ".json", "w").close()
            return (None if says is None else [says(a, b) for a, b in cuts]), why
        answer = {"mute": [{"text": t, "last_listen": {"at": s, "lone": True}} for s, t in at]
                  + [{"text": "fuck", "last_listen": {"at": 700.0, "lone": False}}]}

        def pull(sound, wav, audio_index, abort=None):
            open(wav, "w").close()
            return pulls, "" if pulls else "no sound"
        return lastlisten.imagined("audio.eac3", self.d, LX, answer, pull=pull, hear_cuts=hear_cuts)

    def test_one_that_no_cut_writes_was_imagined(self):
        self.assertEqual(self.imagined(lambda a, b: [word("What?", 100.1, 100.4)]), [[100.0, "God."]])
        (_wav, cuts), = self.asked
        self.assertEqual(len(cuts), len(lastlisten.SHORT_CUTS))
        self.assertGreaterEqual(len(cuts), 12)
        self.assertTrue(all(a < 10000 - 50 and b > 10000 + 100 and b - a <= 1200 for a, b in cuts), cuts)
        self.assertEqual(os.listdir(self.d), [], "the sound is as big as the film's")

    def test_one_cut_that_agrees_is_enough(self):
        for said in ("God", "shit"):                    # which word it is nobody has to agree on
            one = lambda a, b: [word(said, 100.2, 100.5)] if a == 9900 and b == 10150 else []
            self.assertEqual(self.imagined(one), [])
        far = lambda a, b: [word("God", 103.0, 103.3)]
        self.assertEqual(self.imagined(far), [[100.0, "God."]], "another place")

    def test_in_doubt_it_is_muted(self):
        self.assertEqual(self.imagined(None, why="whisper failed"), [])
        self.assertEqual(self.imagined(lambda a, b: [], pulls=False), [])

    def test_each_find_is_asked_for_by_itself_and_only_the_lone_ones(self):
        only_first = lambda a, b: [word("God", 100.1, 100.4)] if a < 10010 < b else []
        self.assertEqual(self.imagined(only_first, at=((100.0, "God."), (400.0, "God."))), [[400.0, "God."]])
        self.assertEqual(len(self.asked[0][1]), 2 * len(lastlisten.SHORT_CUTS))
        self.asked = []
        self.assertEqual(self.imagined(lambda a, b: [], at=()), [])
        self.assertEqual(self.asked, [], "nothing to ask")

    def test_what_was_imagined_is_left_out_of_the_judging(self):
        heard = [word("God.", 10.0, 10.4), word("God.", 20.0, 20.4)]
        got = lastlisten.judge(heard, [], [], [], [], RATE, LX, "G", imagined=[[10.0, "God."]])
        self.assertEqual([m["last_listen"]["at"] for m in got["mute"]], [20.0])
        self.assertEqual((got["heard"], got["imagined"], len(got["known"])), (1, 1, 1))
        self.assertIn("1 heard once and never again", lastlisten.line([got]))


class HearTests(unittest.TestCase):
    """The hearing round the judge, with stand-ins for ffmpeg, whisper and the aligner."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.asked, self.cuts = [], [[0, 2000], [2000, 4500]]

    def hear(self, fail="", aborted=False, **kw):
        def pull(sound, wav, index, abort=None):
            self.asked.append(("pull", sound, index))
            if fail != "pull":
                open(wav, "w").close()
            return fail != "pull", "no sound"

        def listen(wav, prefix, **k):
            self.asked.append(("listen", k["until_cs"], k["apart"], k["only"]))
            if fail == "listen":
                return None, "whisper gave no answer"
            row = {"text": " fuck", "t_dtw": 2130, "p": 0.9, "offsets": {"from": 21000, "to": 21400}}
            with open(prefix + ".json", "w") as f:
                json.dump({"cuts": self.cuts, "transcription": [
                    {"text": " fuck", "offsets": {"from": 21000, "to": 21400}, "tokens": [row]}]}, f)
            return [], "ok"

        def place(words, lx, wav, folder, abort=None):
            self.asked.append(("place", len(words)))
            return {"asked": 1, "placed": 0, "why": None}
        return lastlisten.hear("/x/audio.eac3", self.d, LX, pull=pull, listen=listen, place=place, **kw)

    def test_the_whole_sound_is_heard_at_other_cuts_than_the_first_time(self):
        got, why = self.hear(until_s=70.0, first_cuts=[[0, 1800], [1800, 4000], [4000, 7000]])
        self.assertEqual(([w["text"] for w in got["words"]], got["cuts"]), (["fuck"], self.cuts), why)
        self.assertEqual(self.asked, [("pull", "/x/audio.eac3", 0), ("listen", 7000.0, [1800, 4000], None), ("place", 1)])
        self.assertEqual(os.listdir(self.d), [])        # half a gigabyte of a long film is not left behind

    def test_a_second_round_hears_only_the_places_it_is_given(self):
        got, _why = self.hear(only=[[2000, 4500]])
        self.assertEqual((self.asked[1], len(got["words"])), (("listen", None, [], [[2000, 4500]]), 1))
        got, _why = self.hear(only=[])
        self.assertEqual(got, {"words": [], "cuts": []})

    def test_what_is_said_under_a_looped_line_is_heard(self):
        """Drive 0:43:37, 2026-12-29: whisper wrote one line sixteen times over a talk between two men.
        Eleven copies were thrown away and five muted, and nobody had heard what was said there."""
        def row(n):
            at = 1000 + 100 * n
            return {"text": " what a hell", "offsets": {"from": at * 10, "to": at * 10 + 900}, "tokens": [
                {"text": t, "t_dtw": at + 20 * (k + 1), "p": 0.9,
                 "offsets": {"from": at * 10 + 200 * k, "to": at * 10 + 200 * k + 200}}
                for k, t in enumerate((" what", " a", " hell"))]}

        def listen(wav, prefix, **_k):
            with open(prefix + ".json", "w") as f:
                json.dump({"cuts": self.cuts, "transcription": [row(n) for n in range(6)]}, f)
            return [], "ok"

        def again(wav, a, b, prefix, **k):
            self.asked.append((a <= 1000, b >= 1500, k["max_context"]))
            return ([word("nice", 12, 12.3), word("shit", 12.4, 12.8)], "ok") if self.answers else (None, "nothing")

        def pull(_sound, wav, _index, abort=None):
            open(wav, "w").close()
            return True, ""
        cues = [{"start_cs": 1000, "end_cs": 1600, "text": "What a hell. What a hell."}]
        for self.answers in (True, False):
            self.asked = []
            got, why = lastlisten.hear("/x/audio.eac3", self.d, LX, pull=pull, listen=listen, again=again,
                                       cues=cues, place=lambda *_a, **_k: None)
            self.assertEqual(self.asked, [(True, True, 0)], why)
            said = [w["text"] for w in got["words"]]
            self.assertEqual(("shit" in said, "hell" in said), (self.answers, not self.answers), said)
            self.assertEqual(os.listdir(self.d), [])

    def test_a_listen_that_failed_is_never_a_clean_one(self):
        for what in ("pull", "listen"):
            got, why = self.hear(fail=what)
            self.assertIsNone(got)
            self.assertTrue(why)


if __name__ == "__main__":
    unittest.main()
