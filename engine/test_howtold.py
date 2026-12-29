"""How an edition's lines are told, beside its level: silly words or plain ones, how plainly a line says what happened,
and which kinds of words it mutes. The map says all three ("silly", "wording", "mutes"); here is that every step of a
render hands them on, and that a map without them is the edition it always was. Every line here is ours."""
import inspect
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import deps  # noqa: F401 - the engine's own site-packages, as the app runs it

import lexicon
import pass2
import texttracks

RATE = "24/1"
LX = lexicon.load(None)[0]
SEX = {"id": "m1", "category": "nudity", "label": "Sex", "decision": "blackout+mute", "start_frame": 240, "end_frame": 480}
WORD = {"id": "w1", "category": "language", "text": "damn", "decision": "mute", "start_frame": 600, "end_frame": 612}
TRACKS = [{"id": "m1", "start_frame": 240, "end_frame": 480}]


def of(tier, *moments, **how):
    return dict({"tier": tier, "fingerprint": "f", "media": {"rate": RATE}, "shots": [0, 2400],
                 "moments": [dict(m) for m in moments]}, **how)


def cue(a, b, text):
    return {"track": "s3_full", "role": "full", "start_cs": a * 100, "end_cs": b * 100, "text": text}


class AsTheMapSays(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        patch = mock.patch.object(pass2.lexicon, "load", return_value=(LX, ""))
        patch.start()
        self.addCleanup(patch.stop)

    def spoken(self, text, sm):
        with open(os.path.join(self.d, "subtitles.json"), "w") as f:
            json.dump({"cues": [cue(12, 14, text)]}, f)
        return [r["text"] for r in pass2.spoken_for(sm, TRACKS, RATE, self.d)[0]]

    def test_the_lines_on_a_black_screen_are_as_plain_as_the_wording(self):
        line = "Will you give me oral pleasure?"
        own = dict((t, self.spoken(line, of(t, SEX))) for t in ("G", "PG", "PG-13"))
        self.assertNotEqual(own["PG"], own["PG-13"])
        self.assertEqual(self.spoken(line, of("PG-13", SEX, wording="G")), own["G"])
        self.assertEqual(self.spoken(line, of("G", SEX, wording="PG-13")), own["PG-13"])

    def test_and_have_silly_words_or_plain_ones(self):
        in_it = dict(WORD, start_frame=290, end_frame=330)
        got = [self.spoken("Where is my damn car?", of("G", SEX, in_it, **how)) for how in ({}, {"silly": True}, {"silly": False})]
        self.assertEqual(got[0], got[1])
        self.assertNotEqual(got[0], got[2])

    def test_the_reason_goes_by_the_wording_and_never_says_a_word_the_edition_mutes(self):
        def reason(tier, **how):
            return pass2.reasons_for(of(tier, SEX, **how), TRACKS, RATE, None)["m1"]
        own = dict((t, reason(t)) for t in ("G", "PG", "PG-13"))
        self.assertEqual(len(set(own.values())), 3, own)
        self.assertEqual(reason("PG-13", wording="G"), own["G"])
        self.assertEqual(reason("PG", wording="PG-13"), own["PG"])                      # "sex" is a word it mutes
        self.assertEqual(reason("PG", wording="PG-13", mutes=["god"]), own["PG-13"])    # and here it is none
        self.assertEqual(inspect.getsource(pass2.run).count("reasons_for(sm,"), 2)
        self.assertNotIn("captions.lines_for(", inspect.getsource(pass2.run))

    def described(self, sm, sentence=""):
        sm["moments"][0]["vidangel"] = {"tags": [7]}
        sm["vidangel"] = {"timeline": [{"tag_id": 7, "category": "nudity", "description": sentence, "va_start": 10.0, "va_end": 20.0,
                                        "local_start": 10.0, "local_end": 20.0}]}
        with mock.patch.object(pass2.describe, "ensure", return_value=([], {})) as ensure, \
                mock.patch.object(pass2.linetime, "left_out", return_value=(set(), "")) as slow, \
                mock.patch.object(pass2.progress, "note"):
            pass2.summaries_for(sm, TRACKS, RATE, "/p.mp4", self.d)
        return ensure.call_args[1], slow.call_args_list[0][0][0]

    def test_what_is_going_on_is_told_at_the_wording_without_a_word_the_edition_mutes(self):
        for tier, how, level, sex in (("PG", {}, "PG", "muted"), ("G", {"wording": "PG-13"}, "PG-13", "muted"),
                                      ("PG-13", {"wording": "G"}, "G", True), ("PG", {"wording": "PG-13", "mutes": []}, "PG-13", True)):
            k, jobs = self.described(of(tier, SEX, **how), "A man has sex with a woman.")
            self.assertEqual((k["tier"], k["banned"]("sex")), (level, sex), (tier, how))
            self.assertEqual([j["tier"] for j in jobs], [level])
            if sex == "muted":
                self.assertNotIn("sex", " ".join(e["text"] or "" for e in k["told"]).lower())

    def test_the_word_in_a_mute_is_silly_or_plain_as_the_map_says(self):
        cues = [cue(24, 27, "Give me the damn thing, will you?")]

        def said(**how):
            return [s["line"] for s in pass2.said_in_mutes(of("G", WORD, **how), [], RATE, cues, [])[0]]
        self.assertEqual(len(said()), 1)
        self.assertEqual(said(), said(silly=True))
        self.assertNotEqual(said(), said(silly=False))
        with mock.patch.object(pass2.muteword, "cover", return_value=([], {})) as cover:
            said(silly=False, wording="PG", mutes=[])
        self.assertEqual(cover.call_args[1], {"silly": False, "wording": "PG", "mutes": []})

    def test_the_voices_are_told_so(self):
        for how in ({}, {"silly": False, "wording": "PG", "mutes": []}):
            with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                    mock.patch.object(pass2.voices, "ensure", return_value=(None, {"of": 0})) as ensure:
                pass2.voices_for(of("G", SEX, WORD, **how), [{"id": "say1", "start_frame": 288, "end_frame": 336, "text": "Come."}], {},
                                 TRACKS, RATE, "/f.mkv", 0, [{}], "/scan", self.d)
            self.assertEqual([ensure.call_args[1][k] for k in ("silly", "wording", "mutes")],
                             [how.get(k) for k in ("silly", "wording", "mutes")])

    def test_the_subtitles_and_the_chapters_too(self):
        chapters = [{"start_time": "0.0", "tags": {"title": "The damn car"}}]

        def made(sm):
            streams = [{"index": 3, "codec_type": "subtitle", "codec_name": "subrip", "disposition": {}, "tags": {"language": "eng"}}]
            rec, _info = texttracks.make("f.mkv", streams, chapters, sm, [], RATE, 2400, [cue(12, 14, "Where is my damn car?")], LX,
                                         "eng", self.d, reader=None)
            with open(rec["tracks"][0]["path"]) as f, open(rec["chapters"]) as g:
                return f.read(), g.read()
        in_it = dict(WORD, start_frame=290, end_frame=330)
        own, silly, plain = (made(of("G", in_it, **how)) for how in ({}, {"silly": True}, {"silly": False}))
        self.assertEqual(own, silly)
        self.assertNotEqual(own[0], plain[0])
        self.assertNotEqual(own[1], plain[1])

    def test_and_the_check_of_the_finished_file_expects_the_same_names(self):
        self.assertIn("how=told_as(sm)", inspect.getsource(texttracks.check))


class AnotherEdition(unittest.TestCase):
    def test_a_setting_that_was_moved_makes_another_edition(self):
        for tier, own, moved in (("G", {"silly": True, "wording": "G", "mutes": ["childish", "god", "mild", "strong"]},
                                  ({"silly": False}, {"wording": "PG"}, {"mutes": ["strong"]})),
                                 ("PG", {"silly": False, "wording": "PG", "mutes": ["strong", "god"]},
                                  ({"silly": True}, {"wording": "PG-13"}, {"mutes": []}))):
            was = pass2.render_digest(of(tier, SEX))
            self.assertEqual(pass2.render_digest(of(tier, SEX, **own)), was)
            other = [pass2.render_digest(of(tier, SEX, **dict(own, **how))) for how in moved]
            self.assertEqual(len(set(other + [was])), 4)

    def test_and_so_do_moved_gunshots(self):
        for tier in ("G", "PG"):
            was = pass2.render_digest(of(tier, SEX))
            self.assertEqual(pass2.render_digest(of(tier, SEX, no_shots=tier == "G")), was)
            self.assertNotEqual(pass2.render_digest(of(tier, SEX, no_shots=tier != "G")), was)

    def test_one_told_in_the_words_of_before_is_not_this_one(self):
        """The words are in the picture. But a piece of it knows its own by its frames, so those that
        still say the same are taken over."""
        sm = of("PG", SEX)
        was, piece = pass2.render_digest(sm), pass2.piece_from("/f.mkv", [["x", "/f.mkv"]])
        with mock.patch.object(pass2, "WORDS_REV", pass2.WORDS_REV + 1):
            self.assertNotEqual(pass2.render_digest(sm), was)
            self.assertEqual(pass2.piece_from("/f.mkv", [["x", "/f.mkv"]]), piece)


if __name__ == "__main__":
    unittest.main()
