"""The last listen's rounds in a render (listened.py): what is heard again, what a find changes,
and what a stop costs. The hearing and the judging are lastlisten.py's, with their own tests."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import cancel
import lastlisten
import listened
import segmap
import voices

RATE = "25/1"
SECOND = 80000              # bytes of E-AC3 at 640 kb/s


def word(text, a, b):
    return {"text": text, "start_cs": a, "end_cs": b, "p": 0.9, "placed": True}


class RoundsTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.scan, self.out = os.path.join(self.d, "scan"), os.path.join(self.d, "out")
        for p in (self.scan, self.out):
            os.makedirs(p)
        with open(os.path.join(self.scan, "words.json"), "w") as f:
            json.dump([word("hello", 100, 150), word("damn", 1000, 1040)], f)
        with open(os.path.join(self.scan, "transcript.json"), "w") as f:
            json.dump({"cuts": [[0, 2900], [2900, 6000]]}, f)
        self.map = os.path.join(self.d, "map.json")
        sm = segmap.new_map("f1", "Film (2020).mkv", 60.0, RATE, 320, 180)
        sm.update(tier="G", state="approved", plan={"groups": {}, "tags": {}, "rule": 2}, moments=[
            {"id": "m0000", "category": "violence", "label": "Graphic Violence", "decision": "blackout",
             "start_frame": 100, "end_frame": 150}])
        segmap.save(sm, self.map, "2026-12-29T00:00:00Z")
        self.sound = os.path.join(self.out, "audio.eac3")
        self.write(b"a" * (60 * SECOND))
        self.asked, self.answers, self.doubted, self.unreal = [], [], [], []

    def write(self, data):
        with open(self.sound, "wb") as f:
            f.write(data)

    def sm(self):
        return segmap.load(self.map)[0]

    def hear(self, sound, folder, lx, **kw):
        self.asked.append(kw)
        got = self.answers.pop(0)
        if isinstance(got, str):
            return None, got
        return {"words": got, "cuts": kw.get("only") or [[0, 3000], [3000, 6000]]}, "heard"

    def imagined(self, sound, folder, lx, answer, abort=None):
        self.doubted.append([m["last_listen"]["at"] for m in answer["mute"] if m["last_listen"]["lone"]])
        return self.unreal

    def step(self, base="b", lines=(), mutes=(), abort=None):
        with mock.patch.object(lastlisten, "hear", self.hear), mock.patch.object(lastlisten, "imagined", self.imagined):
            return listened.step(self.sm(), self.map, self.sound, self.out, self.scan, RATE, 60.0,
                                 list(mutes), list(lines), base, abort=abort)

    def cards(self):
        return [m for m in self.sm()["moments"] if m.get("decision_source") == lastlisten.SOURCE]

    def test_a_clean_sound_is_heard_once_and_never_again(self):
        self.answers = [[word("hello", 100, 150)]]
        what, why, line = self.step()
        self.assertEqual((what, why), ("clean", ""))
        self.assertIn("no listed word left", line)
        self.assertEqual(self.step(), (what, why, line))            # a stop after it costs nothing
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.asked[0]["first_cuts"], [[0, 2900], [2900, 6000]])
        self.assertEqual(self.asked[0]["until_s"], 60.0)
        self.assertIsNone(self.asked[0]["only"])

    def test_a_find_goes_into_the_films_map_with_an_id_of_its_own(self):
        self.answers = [[word("damn", 1000, 1040)]]
        self.assertEqual(self.step()[0], "again")
        [card] = self.cards()
        self.assertEqual((card["decision"], card["category"], card["text"]), ("mute", "language", "damn"))
        self.assertLess(card["start_frame"], 251)
        self.assertGreater(card["end_frame"], 259)
        ids = [m["id"] for m in self.sm()["moments"]]
        self.assertEqual(len(set(ids)), 2)
        self.assertIn("m0000", ids)
        self.assertEqual(self.sm()["state"], "approved")

    def test_a_find_nobody_else_has_starts_no_round_when_it_was_imagined(self):
        """It would cost minutes of making the sound again, for a word nobody says."""
        self.answers, self.unreal = [[word("God.", 3000, 3040)]], [[30.0, "God."]]
        what, _why, line = self.step()
        self.assertEqual((what, self.cards(), self.doubted), ("clean", [], [[30.0]]))
        self.assertIn("1 heard once and never again", line)
        self.assertEqual(self.step()[0], "clean")
        self.assertEqual(len(self.asked), 1)

    def test_and_one_that_was_not_is_muted(self):
        self.answers = [[word("God.", 3000, 3040)]]
        self.assertEqual(self.step()[0], "again")
        self.assertEqual([m["text"] for m in self.cards()], ["God."])

    def test_only_the_places_that_changed_are_heard_again(self):
        """The find itself, and every other second that is not byte for byte what was heard: a voice
        or a filled scene made anew because of it."""
        self.answers = [[word("damn", 1000, 1040)], []]
        self.step()
        self.write(b"a" * (10 * SECOND) + b"m" * SECOND + b"a" * (49 * SECOND))
        self.assertEqual(self.step()[0], "clean")
        self.assertEqual(self.asked[1]["only"], [[0, 3000]])

    def test_a_change_far_from_the_find_is_heard_too(self):
        self.answers = [[word("damn", 1000, 1040)], []]
        self.step()
        self.write(b"a" * (10 * SECOND) + b"m" * SECOND + b"a" * (39 * SECOND) + b"v" * SECOND + b"a" * (9 * SECOND))
        self.step()
        self.assertEqual(self.asked[1]["only"], [[0, 3000], [3000, 6000]])

    def test_a_change_counts_from_where_its_block_begins_to_where_it_ends(self):
        """The last block is a short one, and ends with the film."""
        one = {"size": 4 * listened.BLOCK + 100, "blocks": list("abcde")}
        two = dict(one, blocks=list("aXcdY"))
        got = listened.changed(one, two, 4.5)
        each = 4.5 * listened.BLOCK / one["size"]
        self.assertEqual([round(x, 6) for x in got], [round(x, 6) for x in (each, 2 * each, 4 * each, 4.5)])
        self.assertEqual(listened.changed(one, one, 4.5), [])
        self.assertIsNone(listened.changed(one, dict(one, size=7), 4.5))

    def test_a_sound_of_another_length_is_heard_whole(self):
        self.answers = [[word("damn", 1000, 1040)], []]
        self.step()
        self.write(b"a" * (59 * SECOND))
        self.assertEqual(self.step()[0], "clean")
        self.assertIsNone(self.asked[1]["only"])

    def test_other_choices_are_heard_from_the_start(self):
        """Its rounds belong to one set of choices: another level's sound was never heard."""
        self.answers = [[word("damn", 1000, 1040)], [word("hello", 100, 150)]]
        self.step()
        self.write(b"x" * (60 * SECOND))
        self.step(base="another")
        self.assertIsNone(self.asked[1]["only"])

    def test_a_map_made_anew_is_heard_from_the_start(self):
        """Scanned again, the film has lost the cards: the sound says those words again."""
        self.answers = [[word("damn", 1000, 1040)], [word("damn", 1000, 1040)]]
        self.step()
        sm = self.sm()
        sm["moments"] = sm["moments"][:1]
        segmap.save(sm, self.map, "2026-12-29T00:00:00Z")
        self.write(b"x" * (60 * SECOND))
        self.assertEqual(self.step()[0], "again")
        self.assertIsNone(self.asked[1]["only"])
        self.assertEqual(len(self.cards()), 1)

    def test_a_find_whose_card_was_not_written_yet_is_written(self):
        """Stopped between the hearing and the map."""
        self.answers = [[word("damn", 1000, 1040)]]
        with mock.patch.object(listened, "add_cards", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, self.step)
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.step()[0], "again")
        self.assertEqual((len(self.cards()), len(self.asked)), (1, 1))

    def test_a_word_still_heard_after_two_more_tries_stops_the_film_and_says_where(self):
        self.answers = [[word("damn", 1000, 1040)], [word("damn", 2380, 2420)], [word("damn", 2400, 2440)]]
        got = []
        for n in range(3):
            self.write(b"%d" % n * (60 * SECOND))
            got.append(self.step())
        self.assertEqual([g[0] for g in got], ["again", "again", "stop"])
        self.assertIn("0:00:24", got[2][1])
        self.assertNotIn("damn", got[2][1])
        self.assertEqual(len(self.cards()), 2)
        # Start again is another set of tries, not the same answer for ever
        self.answers = [[]]
        self.assertEqual(self.step()[0], "clean")
        self.assertIsNone(self.asked[3]["only"])

    def test_a_word_first_heard_in_the_third_round_is_muted_and_its_place_heard_once_more(self):
        """Another place each time: a night's work was thrown away for a word nobody had tried to mute."""
        self.answers = [[word("damn", 1000, 1040)], [word("damn", 2000, 2040)], [word("damn", 2400, 2440)], []]
        got = []
        for n in range(4):
            self.write(b"%d" % n * (60 * SECOND))
            got.append(self.step()[0])
        self.assertEqual(got, ["again", "again", "again", "clean"])
        self.assertEqual(len(self.cards()), 3)

    def test_a_sound_that_did_not_change_stops_instead_of_going_round_for_ever(self):
        self.answers = [[word("damn", 1000, 1040)]]
        self.step()
        what, why, _line = self.step()
        self.assertEqual(what, "stop")
        self.assertIn("0:00:10", why)
        self.assertEqual(len(self.asked), 1)

    def test_a_made_voice_that_sounds_like_one_is_refused_by_what_it_is(self):
        """Its number in the list may be another line's the next time: the take is named by its sound."""
        lines = [{"id": "s1", "lo": voices.RATE * 20, "hi": voices.RATE * 22, "text": "Dam it", "sha256": "abc"},
                 {"id": "s2", "lo": voices.RATE * 30, "hi": voices.RATE * 31, "text": "Hello", "sha256": "def"}]
        self.answers = [[word("damn", 2050, 2090)]]
        what, _why, _line = self.step(lines=lines, mutes=[(20.0, 22.0)])
        self.assertEqual((what, self.cards()), ("again", []))
        self.assertEqual(listened.refused(self.out, self.sm(), "b"),
                         [{"sha256": "abc", "text": "Dam it", "lo": voices.RATE * 20, "heard": "damn", "drop": False}])
        self.assertEqual(listened.refused(self.out, self.sm(), "another"), [])

    def test_a_listen_that_failed_is_not_a_clean_one(self):
        self.answers = ["whisper is gone", []]
        what, why, _line = self.step()
        self.assertEqual(what, "stop")
        self.assertIn("whisper is gone", why)
        self.assertEqual(self.step()[0], "clean")                   # and it is asked again

    def test_a_stop_is_a_stop(self):
        ev = threading.Event()
        ev.set()
        self.answers = [cancel.REASON]
        self.assertEqual(self.step(abort=ev)[0], "cancelled")


if __name__ == "__main__":
    unittest.main()
