"""The generated voices' step in the render (pass2): after a silent scene's lines are worded for the
level, before its picture is made."""
import inspect
import tempfile
import unittest
from unittest import mock

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it

import pass2


def row(i, a, b, text):
    return {"id": "say%04d" % i, "start_frame": a, "end_frame": b, "text": text}


class StepTests(unittest.TestCase):
    RATE = "24/1"
    SM = {"tier": "PG", "moments": [
        {"id": "m1", "category": "nudity", "label": "Sex", "decision": "blackout+mute",
         "start_frame": 240, "end_frame": 480},
        {"id": "m2", "category": "violence", "label": "Graphic Violence", "decision": "blackout",
         "start_frame": 960, "end_frame": 1200},
        {"id": "w1", "category": "language", "text": "damn", "decision": "mute",
         "start_frame": 600, "end_frame": 612}]}
    TRACKS = [{"id": "m1", "start_frame": 240, "end_frame": 480},
              {"id": "m2", "start_frame": 960, "end_frame": 1200}]
    HEARD = [row(1, 288, 336, "We should not be here."), row(2, 340, 380, "Come with me.")]

    def test_the_lines_are_asked_for_with_the_films_own_sound_and_words(self):
        with mock.patch.object(pass2.spoken, "load", return_value=(["cue"], ["word"], "")) as load, \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
            got = pass2.voices_for(self.SM, self.HEARD, {"track": "s1"}, self.TRACKS, self.RATE,
                                   "/f.mkv", 1, [{"channels": 2}, {"channels": 6}], "/scan", "/out")
        self.assertEqual(got, ("rec", {"of": 2}))
        load.assert_called_once_with("/scan")
        a, k = ensure.call_args
        self.assertEqual(a[0], self.HEARD)
        self.assertEqual([(q["start_frame"], q["end_frame"]) for q in a[1]], [(240, 480)])
        self.assertEqual(a[2:11], (self.RATE, "/f.mkv", 1, {"channels": 6}, [(25.0, 25.5)], ["cue"],
                                   ["word"], "s1", "/out"))
        self.assertEqual(k["avoid"], [(10.0, 20.0), (40.0, 50.0)])
        self.assertEqual(k["level"], "PG")
        self.assertEqual(k["black"], [(240, 480), (960, 1200)])

    def test_the_plan_goes_with_it_for_it_says_which_words_are_muted(self):
        by_hand = {"rule": 1, "groups": {"word:hell": "mute"}, "tags": {}}
        for sm in (self.SM, dict(self.SM, plan=by_hand)):
            with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                    mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
                pass2.voices_for(sm, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
            self.assertEqual(ensure.call_args[1]["plan"], sm.get("plan"))

    def test_no_voice_is_learned_from_a_sound_that_is_taken_away(self):
        """A scream whose picture stays is a stretch of its own, no black screen and no word."""
        sm = dict(self.SM, moments=self.SM["moments"] + [
            {"id": "q1", "category": "language", "label": "Graphic Violence", "decision": "mute", "start_frame": 720,
             "end_frame": 864, "vidangel": {"sound_only": True}}])
        with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
            pass2.voices_for(sm, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        self.assertEqual(ensure.call_args[1]["avoid"], [(10.0, 20.0), (30.0, 36.0), (40.0, 50.0)])
        self.assertEqual(ensure.call_args[0][6], [(25.0, 25.5)])               # it is no muted word

    def test_a_film_written_in_capitals_is_asked_for_in_sentences(self):
        cues = [{"track": "s1", "start_cs": 2300, "end_cs": 2700, "text": "GIVE ME THE DAMN THING, WILL YOU?"},
                {"track": "s1", "start_cs": 3000, "end_cs": 3200, "text": "NO!"}]
        heard = [row(1, 288, 336, "WE SHOULD NOT BE HERE.")]
        with mock.patch.object(pass2.spoken, "load", return_value=(cues, [], "")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 1})) as ensure:
            pass2.voices_for(self.SM, heard, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        a, k = ensure.call_args
        self.assertEqual((a[0][0]["text"], a[0][0]["id"]), ("We should not be here.", "say0001"))
        self.assertEqual(heard[0]["text"], "WE SHOULD NOT BE HERE.")              # what is printed stays as it is
        self.assertTrue(k["sentences"][0]["line"].startswith("Give me the "))
        self.assertEqual(k["sentences"][0]["line"][1:], k["sentences"][0]["line"][1:].lower())
        self.assertEqual([c["text"] for c in a[7]][1], "No!")

    def test_a_film_in_another_language_is_not_given_english_words(self):
        """One English word in a Korean sentence, or an English line learned from it. A track that does not
        say its language is asked like any other."""
        with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
            def of(tags):
                return pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0,
                                        [{"tags": tags}], "/scan", "/out")
            rec, info = of({"language": "kor"})
            self.assertEqual((rec, info["of"], ensure.call_count), (None, 2, 0))
            self.assertIn("not in English", info["why"])
            for tags in ({"language": "eng"}, {"language": "en-US"}, {"language": "en-CA"}, {"language": "und"}, {"language": "mul"}, {}, None):
                self.assertEqual(of(tags)[0], "rec", tags)

    def test_every_muted_word_is_asked_for_with_its_sentence(self):
        """No mute is to be left empty (the user's rule, 2026-12-28)."""
        cues = [{"track": "s1", "start_cs": 2300, "end_cs": 2700, "text": "Give me the damn thing, will you?"}]
        with mock.patch.object(pass2.spoken, "load", return_value=(cues, [], "")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 0})) as ensure:
            pass2.voices_for(self.SM, [], {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
            (s,), = [ensure.call_args[1]["sentences"]]
            pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out",
                             words=False)
        self.assertEqual([(g["lo"], g["hi"]) for g in s["gaps"]], [(1200000, 1224000)])
        self.assertIn(s["gaps"][0]["word"], s["line"])
        self.assertNotIn("damn", s["line"])
        self.assertEqual(ensure.call_args[1]["sentences"], [])

    def test_a_bleep_is_a_mute_like_any_other(self):
        """It is made as silence (pass2.MUTE_DECISIONS), and nobody asked for a word in it."""
        cues = [{"track": "s1", "start_cs": 2300, "end_cs": 2700, "text": "Give me the damn thing, will you?"},
                {"track": "s1", "start_cs": 3000, "end_cs": 3200, "text": "It was never yours."}]

        def said(decision):
            sm = {"tier": "PG", "moments": [dict(self.SM["moments"][2], decision=decision), {
                "id": "w3", "category": "language", "text": "damn", "decision": decision, "start_frame": 700,
                "end_frame": 840, "vidangel": {"slot": True}}]}
            return pass2.said_in_mutes(sm, [], self.RATE, cues, [])
        self.assertEqual([len(x) for x in said("mute")][:2], [1, 1])
        self.assertEqual(said("bleep"), said("mute"))

    def test_the_lines_of_a_long_mute_are_asked_for_too(self):
        """One clean word is no answer to ten seconds of talk that are silent."""
        sm = dict(self.SM, moments=self.SM["moments"][:2] + [
            {"id": "w3", "category": "language", "text": "damn", "decision": "mute", "start_frame": 600,
             "end_frame": 840, "vidangel": {"slot": True}}])
        cues = [{"track": "s1", "start_cs": 2600, "end_cs": 2800, "text": "Give me the damn thing."},
                {"track": "s1", "start_cs": 3000, "end_cs": 3200, "text": "It was never yours."}]
        with mock.patch.object(pass2.spoken, "load", return_value=(cues, [], "")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 0})) as ensure:
            pass2.voices_for(sm, [], {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        k = ensure.call_args[1]
        self.assertEqual(k["sentences"], [])
        self.assertEqual(k["listen"], [[30.0, 32.0]])                 # not to the line with the word
        self.assertEqual([(u["kind"], u["lo"]) for u in k["longer"]], [("long", 26 * 48000), ("long", 30 * 48000)])
        self.assertNotIn("damn", k["longer"][0]["text"])

    def test_a_word_behind_a_silent_black_screen_is_its_lines(self):
        """Its line is said again there, all of it."""
        sm = dict(self.SM, moments=self.SM["moments"][:2] + [
            {"id": "w2", "category": "language", "text": "damn", "decision": "mute", "start_frame": 300, "end_frame": 312}])
        cues = [{"track": "s1", "start_cs": 1200, "end_cs": 1400, "text": "Give me the damn thing."}]
        with mock.patch.object(pass2.spoken, "load", return_value=(cues, [], "")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 0})) as ensure:
            pass2.voices_for(sm, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        self.assertEqual(ensure.call_args[1]["sentences"], [])

    def test_a_long_mutes_lines_are_told_from_the_captions_beside_them(self):
        cues = [{"track": "s1", "start_cs": 2300, "end_cs": 2700, "text": "Give me the damn thing, will you?"}]
        with mock.patch.object(pass2.longmute, "lines", return_value=[]) as lines:
            pass2.said_in_mutes(self.SM, self.TRACKS, self.RATE, cues, [])
        self.assertIs(lines.call_args[0][5], cues)

    def test_with_the_fill_switched_off_a_mute_is_plain_silence(self):
        """What Settings says of it. The lines of a silent black screen are said all the same."""
        self.assertIs(pass2.mutes_are_said(False, "fill/r3"), True)
        self.assertIs(pass2.mutes_are_said(False, None), False)
        self.assertIs(pass2.mutes_are_said(True, "fill/r3"), False)            # cut: the times are others
        self.assertIn("words=mutes_are_said(is_cut, filled_by)", inspect.getsource(pass2.run))
        cues = [{"track": "s1", "start_cs": 2300, "end_cs": 2700, "text": "Give me the damn thing, will you?"}]
        for filled_by, words in (("fill/r3", 1), (None, 0)):
            with mock.patch.object(pass2.spoken, "load", return_value=(cues, [], "")), \
                    mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
                pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out",
                                 words=pass2.mutes_are_said(False, filled_by))
            self.assertEqual((len(ensure.call_args[0][0]), len(ensure.call_args[1]["sentences"])), (2, words))

    def test_words_that_cannot_be_read_do_not_cost_the_lines(self):
        with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                mock.patch.object(pass2.muteword, "cover", side_effect=RuntimeError("boom")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
            pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        self.assertEqual(ensure.call_args[1]["sentences"], [])

    def test_somebody_young_is_asked_after_once_a_black_screen_with_all_that_lies_in_it(self):
        """Who is in it may be said in one sentence, and what happens in the next one's."""
        def m(i, a, b, category="nudity", decision="blackout+mute", **k):
            return dict({"id": i, "category": category, "label": "Sex", "decision": decision, "start_frame": a,
                         "end_frame": b}, **k)
        sm = {"tier": "PG", "vidangel": {"timeline": ["every entry"]}, "moments": [
            m("a", 240, 480), m("b", 480, 600, "violence", "blackout"), m("left in", 300, 320, decision="keep"),
            m("word", 590, 610, "language", "mute"), m("c", 960, 1200),
            m("heard", 1440, 1680, "language", "mute", vidangel={"sound_only": True}), m("remark", 1920, 2040, "language", "mute")]}
        asked = []

        def young(moments, rows):
            self.assertEqual(rows, ["every entry"])            # who is in it may stand in the entry beside it
            asked.append([x["id"] for x in moments])
            if "heard" in asked[-1]:
                raise ValueError("nobody can say")             # then nobody speaks there, and only there
            return "b" in asked[-1]
        with mock.patch.object(pass2.told, "young", side_effect=young, create=True):
            got = pass2.young_scenes(sm, self.RATE)
        self.assertEqual(asked, [["a", "b", "left in", "word"], ["c"], ["heard"], ["remark"]])
        self.assertEqual(got, [(10.0, 25.0), (60.0, 70.0)])

    def test_a_scene_with_a_teenage_girl_in_it_has_no_job_and_the_same_with_grown_people_has(self):
        cues = [{"track": "s1", "start_cs": 1200, "end_cs": 1400, "text": "We should not be here."},
                {"track": "s1", "start_cs": 1600, "end_cs": 1800, "text": "Give me the damn thing."}]

        def asked(who, *split, **k):
            text = ["A man and %s lie together. The man unbuttons her shirt." % who]
            if split:
                text = ["A man and %s lie together." % who, "The man unbuttons her shirt."]
            scene = [dict(self.SM["moments"][0], vidangel={"heading": "Sex", "descriptions": text}, **k)]
            sm = {"tier": "G", "moments": scene + [dict(self.SM["moments"][2], start_frame=400, end_frame=412)]}
            tracks = self.TRACKS[:1] if k.get("category") != "language" else []
            with mock.patch.object(pass2.spoken, "load", return_value=(cues, [], "")), \
                    mock.patch.object(pass2.voices, "model_ready", return_value=(True, "")), \
                    mock.patch.object(pass2.voices, "_ask", return_value="nobody works here") as work, \
                    mock.patch.object(pass2.voices.procs, "run_capture", return_value=mock.Mock(aborted=False, returncode=0)), \
                    mock.patch.object(pass2.voices, "_save", wraps=pass2.voices._save) as save, \
                    tempfile.TemporaryDirectory() as d:
                _rec, info = pass2.voices_for(sm, self.HEARD if tracks else [], {}, tracks, self.RATE, "/f.mkv", 0, [{}], "/scan", d)
            specs = [c[0][1] for c in save.call_args_list if str(c[0][0]).endswith("spec.json")]
            return work.call_count, [len(x["lines"]) + len(x["sentences"]) for x in specs], info["left"]
        for split in ((), (True,)):
            calls, jobs, _left = asked("a woman", *split)
            self.assertTrue(calls == 1 and jobs[0] >= 2, (calls, jobs))
            self.assertEqual(asked("a teenage girl", *split), (0, [], {pass2.voices.YOUNG: 2}))
        heard = {"category": "language", "decision": "mute"}
        calls, jobs, _left = asked("a woman", **heard)
        self.assertEqual(asked("a teenage girl", **heard)[:2], (0, []))

    def test_a_film_made_before_nobody_spoke_there_is_not_the_answer(self):
        """And every other film keeps the edition it has. Nor does a film fail over the question."""
        with mock.patch.object(pass2.voices, "model_ready", return_value=(True, "")):
            def of(**k):
                with mock.patch.object(pass2, "young_scenes", **k):
                    return pass2.voicing(dict(self.SM, media={"rate": self.RATE}))
            self.assertEqual(of(return_value=[]), pass2.voices.made_by())
            got = [of(return_value=[(10.0, 20.0)]), of(return_value=[(10.0, 21.0)]), of(side_effect=ValueError("no")),
                   pass2.voices.made_by()]
            self.assertEqual(len(set(got)), 4)

    def test_the_voices_are_told_where_somebody_young_is(self):
        with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                mock.patch.object(pass2, "young_scenes", return_value=[(10.0, 20.0)]) as young, \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
            pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        young.assert_called_once_with(self.SM, self.RATE)
        self.assertEqual(ensure.call_args[1]["young"], [(10.0, 20.0)])

    def test_when_nobody_can_say_who_is_in_a_scene_nobody_speaks(self):
        with mock.patch.object(pass2.spoken, "load", return_value=([], [], "")), \
                mock.patch.object(pass2, "young_scenes", side_effect=ValueError("no")), \
                mock.patch.object(pass2.voices, "ensure", return_value=("rec", {"of": 2})) as ensure:
            rec, info = pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}], "/scan", "/out")
        self.assertEqual((rec, ensure.call_count), (None, 0))
        self.assertIn("could not be made", info["why"])

    def test_no_line_is_no_question(self):
        with mock.patch.object(pass2.voices, "ensure") as ensure:
            rec, info = pass2.voices_for(dict(self.SM, moments=self.SM["moments"][:2]), [], {}, self.TRACKS, self.RATE, "/f.mkv", 0, [{}],
                                         "/scan", "/out")
        self.assertEqual((rec, info["of"]), (None, 0))
        ensure.assert_not_called()

    def test_a_film_with_no_sound_to_learn_a_voice_from_keeps_its_captions(self):
        with mock.patch.object(pass2.voices, "ensure") as ensure:
            for aidx, streams in ((None, []), (2, [{}])):
                rec, info = pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE,
                                             "/f.mkv", aidx, streams, "/scan", "/out")
                self.assertEqual((rec, info["of"], bool(info["why"])), (None, 2, True))
        ensure.assert_not_called()

    def test_whatever_goes_wrong_the_lines_stay_captions(self):
        with mock.patch.object(pass2.spoken, "load", side_effect=RuntimeError("boom")):
            rec, info = pass2.voices_for(self.SM, self.HEARD, {}, self.TRACKS, self.RATE, "/f.mkv",
                                         0, [{}], "/scan", "/out")
        self.assertIsNone(rec)
        self.assertEqual(info["of"], 2)
        self.assertIn("boom", info["why"])

    def test_where_a_made_voice_speaks_for_the_reason_line(self):
        rec = {"lines": [{"ok": True, "lo": 480000, "hi": 520000},
                         {"ok": False, "lo": 600000, "hi": 640000},
                         {"ok": True, "kind": "word", "lo": 700000, "hi": 720000}]}   # it is heard there anyway
        self.assertEqual(pass2.voiced_frames(rec, self.RATE), [(240, 260)])
        self.assertEqual(pass2.voiced_frames(None, self.RATE), [])

    def test_an_edition_with_voices_is_not_the_one_without(self):
        old = pass2.render_digest(self.SM, "m/w/f", "fill/r3")
        self.assertEqual(pass2.render_digest(self.SM, "m/w/f", "fill/r3", None), old)
        self.assertNotEqual(pass2.render_digest(self.SM, "m/w/f", "fill/r3", "voice/r1"), old)

    def test_only_a_film_with_something_muted_is_made_with_voices(self):
        """So that an edition nothing is said in anew is not made again for the voices' sake."""
        with mock.patch.object(pass2.voices, "model_ready", return_value=(True, "")):
            self.assertEqual(pass2.voicing(self.SM), pass2.voices.made_by())
            self.assertIsNone(pass2.voicing({"tier": "PG", "moments": self.SM["moments"][1:2]}))
            self.assertEqual(pass2.voicing({"tier": "PG", "moments": self.SM["moments"][2:]}), pass2.voices.made_by())
        with mock.patch.object(pass2.voices, "model_ready", return_value=(False, "absent")):
            self.assertIsNone(pass2.voicing(self.SM))

    def test_an_edition_made_by_other_rules_is_not_the_answer(self):
        """What is asked again of the voices is asked again of the film."""
        with mock.patch.object(pass2.voices, "model_ready", return_value=(True, "")):
            now = pass2.voicing(self.SM)
            with mock.patch.object(pass2.voices, "SETTLED", pass2.voices.SETTLED + 1):
                self.assertNotEqual(pass2.voicing(self.SM), now)

    def test_the_render_has_them_said_before_it_draws_and_puts_them_in_the_sound(self):
        src = inspect.getsource(pass2.run)
        at = [src.index(s) for s in ("spoken_for(sm,", "voices_for(sm, heard,", "voices.printed(heard,",
                                     "voiced=voiced_frames(said_rec, rate)", "summaries_for(sm,",
                                     "draw_captions(texts,", "sound_track(source,")]
        self.assertEqual(at, sorted(at))
        self.assertIn("voices=said_rec", src)
        self.assertEqual(src.count("render_digest(sm, described, filled_by, voiced_by"), 4)


class LongerMuteTests(unittest.TestCase):
    """A clean word that goes on to the end of one the mute cut in half (voices.widened): the film's half is silent
    where the word is really said, and nowhere else."""

    SPANS, FULL, RATE = [(12.0, 12.5), (13.5, 14.0), (20.0, 21.0)], [(30.0, 40.0)], 48000
    LONGER = [(12.0, 12.7), (13.5, 14.1), (20.0, 21.0)]

    def rec(self):
        return {"sound": "/v.f32", "lines": [
            {"id": "w%d" % i, "kind": "word", "ok": True, "lo": int(a * 48000), "hi": int(round(b * 48000)), "offset": 0,
             "mute": [int(a * 48000), int(m * 48000)]} for i, ((a, m), (_a, b)) in enumerate(zip(self.SPANS[:2], self.LONGER))]}

    def track(self, *a, **k):
        """soundfill.track, whose proof never passes the words `lost`."""
        spans, said = a[3], [l for l in k["voices"]["lines"] if l["ok"]]
        self.asked.append((list(spans), [l["id"] for l in said]))
        if self.lost is None:
            return None, "no room on the disk"
        at = lambda s: [int(round(t * 48000)) for t in s]
        return {"rate": 48000, "identity": "M/r3", "scenes": [], "beds": [],
                "gaps": [{"span": list(s), "lo": at(s)[0], "hi": at(s)[1], "at": at(s), "filled": True, "why": ""} for s in spans],
                "lines": [{"id": l["id"], "lo": l["lo"], "hi": l["hi"], "why": "not proven" if l["id"] in self.lost else ""}
                          for l in said]}, ""

    def make(self, lost):
        self.asked, self.lost, ran = [], lost, []
        with mock.patch.object(pass2.soundfill, "track", side_effect=self.track), \
                mock.patch.object(pass2.procs, "run_capture", side_effect=lambda cmd, **k: (
                    ran.append(cmd), mock.Mock(aborted=False, returncode=0, stderr=""))[1]), \
                mock.patch.object(pass2.progress, "note"):
            stream = {"channel_layout": "5.1", "channels": 6}
            failed, fills, _info = pass2.sound_track("/f.mkv", 0, stream, self.SPANS, self.FULL, "24/1", "/w", "/w/a.eac3",
                                                     fill="M/r3", voices=self.rec())
            self.assertIsNone(failed)
            plain = pass2.plain_sound("/f.mkv", 0, stream, self.SPANS, self.FULL, "24/1", "/w/a.eac3")
        return fills, ran, plain

    def test_the_track_is_made_with_the_mutes_as_long_as_their_words(self):
        fills, ran, _plain = self.make(())
        self.assertEqual((self.asked, ran), ([(self.LONGER, ["w0", "w1"])], []))
        self.assertEqual(pass2.voices.made_with(self.SPANS, fills), self.LONGER)

    def test_without_a_track_the_plain_mutes_are_the_maps(self):
        fills, ran, plain = self.make(None)
        self.assertEqual((fills, ran), (None, [plain]))
        self.assertEqual(pass2.voices.made_with(self.SPANS, fills), self.SPANS)

    def test_a_word_that_is_taken_back_gives_the_film_its_half_back(self):
        """And only that one: the track is made once more without it."""
        fills, ran, _plain = self.make(("w1",))
        now = self.LONGER[:1] + self.SPANS[1:]
        self.assertEqual((self.asked, ran), ([(self.LONGER, ["w0", "w1"]), (now, ["w0"])], []))
        self.assertEqual(pass2.voices.made_with(self.SPANS, fills), now)

    def test_the_gate_and_the_last_listen_go_by_the_mutes_it_was_made_with(self):
        src = inspect.getsource(pass2.run)
        at = [src.index(s) for s in ("spans = mute_spans(word_mutes(sm), rate)", "sound_track(source, aidx, astream, spans",
                                     "spans = voices.made_with(spans, fills)", "listen_for = (list(spans)", "listened.step(")]
        self.assertEqual(at, sorted(at))


if __name__ == "__main__":
    unittest.main()
