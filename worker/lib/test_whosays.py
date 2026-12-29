import unittest

import numpy as np

import whosays


class Cast(object):
    """Two people, 0 and 1, and a third who is never in the scene. A print is told from its sound: 0 is [1, 0, 0]."""
    centre = {0: np.array([1.0, 0, 0]), 1: np.array([0, 1.0, 0]), 2: np.array([0, 0, 1.0])}

    def whose(self, v, a, b):
        likes = sorted(((float(c @ v), k) for k, c in self.centre.items()), reverse=True)
        return (likes[0][1], likes[0][0], likes[0][0] - likes[1][0])


def turn(a, b, who, text="We go down to the river.", **k):
    return dict(dict(a=a, b=b, begin=a, end=b, text=text, cap=int(a * 10), of=1, dash=False, who=who), **k)


class WhoTests(unittest.TestCase):
    """Who says a line nobody can hear: the talk round it, the people who are in it and how each turn follows
    the one before."""

    def talk(self, turns, said=None):
        self.asked = []
        self.turns = sorted(turns, key=lambda t: t["begin"])

        def listen(some):
            self.asked += [(t["a"], t["b"]) for t in some]
            out = []
            for t in some:
                if t["who"] is None:
                    out.append((None, 0.0))
                else:
                    v = np.zeros(3)
                    v[t["who"]] = 1.0
                    out.append((v, t["b"] - t["a"]))
            return out
        return whosays.Talk(self.turns, Cast(), listen)

    def a_talk_of_two(self, missing, before="We go down to the river.", text="And then we swim."):
        at, out = 100.0, []
        for n in range(10):
            out.append(turn(at, at + 1.9, n % 2))
            at += 2.4
        out[5] = turn(out[5]["a"], out[5]["b"], None, text)
        out[4]["text"] = before
        if missing == "goes on":
            out[5]["begin"] = out[5]["a"] = out[4]["b"]
        return out

    def test_a_sentence_that_goes_on_is_the_same_persons(self):
        turns = self.a_talk_of_two("goes on", "We go down to the river and", "then we swim over to the island.")
        turns[6]["who"] = 1
        who, chance = self.talk(turns).who(turns[5]["a"], turns[5]["b"])
        self.assertEqual((who, chance > .8), (0, True))

    def test_an_answer_is_the_other_ones(self):
        turns = self.a_talk_of_two("", "Do we go down to the river?", "Yes.")
        turns[6]["who"], turns[7]["who"] = 0, 0
        who, chance = self.talk(turns).who(turns[5]["a"], turns[5]["b"])
        self.assertEqual((who, chance > .7), (1, True))

    def test_it_is_not_sure_of_a_line_between_two_people_that_tells_nothing(self):
        turns = self.a_talk_of_two("", "We go down to the river.", "The boat is over there.")
        _who, chance = self.talk(turns).who(turns[5]["a"], turns[5]["b"])
        self.assertLess(chance, whosays.SURE)

    def test_what_is_heard_of_it_counts(self):
        turns = self.a_talk_of_two("", "We go down to the river.", "The boat is over there.")
        got = self.talk(turns).who(turns[5]["a"], turns[5]["b"], (np.array([0, 1.0, 0]), .6))
        self.assertEqual((got[0], got[1] >= whosays.SURE), (1, True))

    def test_the_talk_does_not_beat_what_is_heard(self):
        """What is heard is most like one, and the talk says the other: then it is nobody's."""
        turns = self.a_talk_of_two("goes on", "We go down to the river and", "then we swim over to the island.")
        v = np.array([.50, .52, 0])
        self.assertIsNone(self.talk(turns).who(turns[5]["a"], turns[5]["b"], (v, .5)))

    def test_nobody_is_told_where_nobody_is_known(self):
        self.assertIsNone(self.talk([turn(10.0, 12.0, None)]).who(10.0, 12.0))
        self.assertIsNone(self.talk([]).who(10.0, 12.0))

    def test_a_time_no_turn_is_at_has_nobody(self):
        self.assertIsNone(self.talk(self.a_talk_of_two("")).who(500.0, 501.0))

    def test_only_what_is_near_is_listened_to_and_once(self):
        turns = self.a_talk_of_two("") + [turn(4000.0, 4002.0, 2)]
        talk = self.talk(turns)
        for _twice in range(2):
            talk.who(turns[5]["a"], turns[5]["b"])
        self.assertEqual((len(self.asked), (4000.0, 4002.0) in self.asked), (10, False))

    def test_a_turn_too_near_a_mute_names_nobody_for_the_scene(self):
        """It is heard, and counts as that; but nobody is in the scene because of it alone."""
        turns = self.a_talk_of_two("")
        for t in turns:
            t["near"] = True
        self.assertIsNone(self.talk(turns).who(turns[5]["a"], turns[5]["b"]))


if __name__ == "__main__":
    unittest.main()
