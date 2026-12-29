"""The generated voices, engine side (voices.py: what would only be read is said)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from fractions import Fraction
from unittest import mock

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it
import numpy as np

import cancel
import lexicon
import versions
import voices

RATE = Fraction(24, 1)                    # a frame is 2000 samples: sums a reader can do


def row(i, a, b, text):
    return {"id": "say%04d" % i, "start_frame": a, "end_frame": b, "text": text}


QUIET = [{"start_frame": 0, "end_frame": 2400}]


def said(rows, quiet=QUIET):
    return voices.utterances(rows, quiet, RATE)


class UtteranceTests(unittest.TestCase):
    def test_a_caption_is_one_line_on_one_breath(self):
        got = said([row(1, 24, 72, "I have a bit of a tummy,\nlike somebody else.")])
        self.assertEqual([u["text"] for u in got], ["I have a bit of a tummy, like somebody else."])
        self.assertEqual((got[0]["lo"], got[0]["captions"]), (48000, ["say0001"]))

    def test_two_people_in_one_caption_are_two_lines_one_after_the_other(self):
        a, b = said([row(1, 0, 48, "- You'd do that to me?\n- I would.")])
        self.assertEqual((a["text"], b["text"]), ("You'd do that to me?", "I would."))
        self.assertEqual(a["captions"], b["captions"])
        self.assertEqual(a["lo"], 0)
        self.assertTrue(0 < b["lo"] < 96000)
        self.assertLessEqual(a["hi"], b["lo"])

    def test_a_question_whose_answer_is_only_a_yes_is_not_asked_in_the_answerers_voice(self):
        cues = [{"track": "s1", "start_cs": 0, "end_cs": 300, "text": "-You would go?\n-Yes. Yes."}]
        words = [{"text": t, "start_cs": a, "end_cs": b} for t, a, b in (
            ("You", 0, 40), ("would", 40, 60), ("go?", 60, 120), ("Yeah.", 120, 200), ("Yeah.", 200, 300))]
        u, v = voices.utterances([row(1, 0, 72, "You would go?"), row(2, 74, 120, "and never come back?")], QUIET, RATE,
                                 cues, words)
        self.assertEqual((u["text"], u["said"], u["turn"]), ("You would go?", [0, 1.2], [0, 1.2]))
        self.assertNotIn("turn", v)                            # and it does not go on in the next caption

    def test_a_sentence_over_two_captions_is_said_once_through(self):
        got = said([row(1, 0, 48, "It's unfortunate what we find pleasing\nto the touch"),
                    row(2, 50, 96, "and pleasing to the eye\nis seldom the same."),
                    row(3, 100, 120, "Is it?")])
        self.assertEqual([u["captions"] for u in got], [["say0001", "say0002"], ["say0003"]])
        self.assertEqual(got[0]["text"], "It's unfortunate what we find pleasing to the touch "
                                         "and pleasing to the eye is seldom the same.")

    def test_a_pause_or_a_finished_sentence_is_the_end_of_a_line(self):
        self.assertEqual(len(said([row(1, 0, 24, "Fabienne,"), row(2, 60, 96, "come with me.")])), 2)
        self.assertEqual(len(said([row(1, 0, 24, "No."), row(2, 25, 48, "never mind.")])), 2)

    def test_a_line_may_run_on_until_the_next_one_or_until_the_film_is_heard_again(self):
        a, b = said([row(1, 0, 24, "Yes."), row(2, 240, 264, "No.")],
                    [{"start_frame": 0, "end_frame": 288}])
        self.assertLess(a["hi"], b["lo"])
        self.assertGreater(a["hi"], 48000)              # longer than its caption if it needs to be
        self.assertEqual(b["hi"], 288 * 2000)           # and never past the silence

    def test_a_line_is_not_given_the_time_of_another_silence(self):
        a, _b = said([row(1, 0, 24, "Yes."), row(2, 240, 264, "No.")],
                     [{"start_frame": 0, "end_frame": 48}, {"start_frame": 200, "end_frame": 288}])
        self.assertEqual(a["hi"], 48 * 2000)


class WordingTests(unittest.TestCase):
    def test_a_muted_words_dash_is_a_break_in_the_line_and_never_a_word(self):
        self.assertEqual(voices.speakable("On a woman it is very \u2014."), "On a woman it is very...")
        self.assertEqual(voices.speakable("I don't \u2014 know."), "I don't... know.")

    def test_a_line_that_breaks_off_breaks_off(self):
        self.assertEqual(voices.speakable("You didn't listen to the--"), "You didn't listen to the...")

    def test_a_small_l_the_reader_took_for_a_capital_i_is_put_right(self):
        self.assertEqual(voices.speakable("lf they find us, they'll go."), "If they find us, they'll go.")
        self.assertEqual(voices.speakable("ls it far?"), "Is it far?")

    def test_a_line_of_nothing_but_the_dash_is_nothing(self):
        self.assertEqual(voices.speakable("\u2014"), "")


class CapitalsTests(unittest.TestCase):
    """The voice model spells capitals out, a letter at a time, and some discs write every caption in them."""
    LOUD = [{"text": t} for t in ("WHERE HAVE YOU BEEN?", "I TOLD YOU TO WAIT.", "NO!", "[DOOR SLAMS]")]

    def test_a_film_written_in_capitals_is_said_in_sentences(self):
        got = [voices.in_sentences([{"id": 7, "text": t}], self.LOUD)[0] for t in (
            "WHERE WERE YOU? I'M HERE.", "NO!", "- JOHN: SIT DOWN.\n- WHY SHOULD I?", "TURN THE TV OFF\u2026 REN\u00c9.",
            "[MOANS]")]
        self.assertEqual([g["text"] for g in got], [
            "Where were you? I'm here.", "No!", "- Sit down.\n- Why should I?", "Turn the TV off\u2026 Ren\u00e9.", ""])
        self.assertEqual(got[0]["id"], 7)

    def test_in_any_other_film_only_a_line_that_shouts_is(self):
        film = [{"text": t} for t in ("Where have you been?", "I told you to wait.", "GET OUT OF HERE!")]
        got = voices.in_sentences([{"text": t} for t in ("GET OUT OF HERE!", "FBI!", "Turn on the TV.", "JOHN: Sit down.")], film)
        self.assertEqual([g["text"] for g in got], ["Get out of here!", "FBI!", "Turn on the TV.", "JOHN: Sit down."])
        self.assertEqual(voices.in_sentences([], None), [])


class TalkTests(unittest.TestCase):
    """What of the film may be a sample of somebody's voice."""
    CUES = [{"track": "s3", "start_cs": 100, "end_cs": 300, "text": "I will be home by six."},
            {"track": "s3", "start_cs": 1000, "end_cs": 1200, "text": "Take the car."},
            {"track": "s4", "start_cs": 100, "end_cs": 300, "text": "Je rentre."},
            {"track": "s3", "start_cs": 2000, "end_cs": 2300, "text": "[door slams]"},
            {"track": "s3", "start_cs": 4000, "end_cs": 4200, "text": "- Now?\n- Yes, now."}]

    def test_the_lines_of_one_track_in_order(self):
        got = voices.talk(self.CUES, [], "s3", [])
        self.assertEqual([t["text"] for t in got],
                         ["I will be home by six.", "Take the car.", "Now?", "Yes, now."])
        self.assertAlmostEqual(got[0]["a"], 1.0)

    def test_a_line_that_is_only_a_yes_is_somebody_too(self):
        """Its time was counted as the other's, and their voice was learned from both."""
        cues = [{"track": "s1", "start_cs": 1000, "end_cs": 1300, "text": "-You would go?\n-Yes. Yes."}]
        words = [{"text": t, "start_cs": a, "end_cs": b} for t, a, b in (
            ("You", 1000, 1040), ("would", 1040, 1060), ("go?", 1060, 1120), ("Yeah.", 1120, 1200), ("Yeah.", 1200, 1300))]
        self.assertEqual(voices.talk(cues, words, "s1", []), [
            {"a": 10.0, "b": 11.2, "text": "You would go?"}, {"a": 11.3, "b": 13.0, "text": "Yes. Yes."}])

    def test_nothing_from_the_time_of_a_swear_word_is_ever_a_sample(self):
        # The user's rule, 2026-12-27.
        got = voices.talk(self.CUES, [], "s3", [(11.9, 12.4)])
        self.assertNotIn("Take the car.", [t["text"] for t in got])
        # Nor the breath either side of it: a mute ends a little before a word's last sound can.
        got = voices.talk(self.CUES, [], "s3", [(12.1, 12.4)])
        self.assertNotIn("Take the car.", [t["text"] for t in got])

    def test_a_film_with_subtitles_goes_by_them_with_no_line_behind_a_black_screen_too(self):
        """Then nobody had picked a track, and two people without a pause between them were one."""
        cues = [{"track": t, "start_cs": a, "end_cs": b, "text": text} for t, a, b, text in (
            ("s1", 1000, 1200, "Come in.\nIt is open."), ("s1", 1300, 1400, "Thank you."),
            ("s2", 1000, 1200, "[knocking]"), ("s2", 1300, 1400, "Thank you."))]
        words = [{"start_cs": 1000 + 40 * i, "end_cs": 1040 + 40 * i, "text": w, "prob": .9}
                 for i, w in enumerate("Come in. It is open. Thank you.".split())]
        self.assertEqual([t["text"] for t in voices.talk(cues, words, None, [])], ["Come in. It is open.", "Thank you."])

    def test_every_turn_of_the_film_is_there_to_tell_who_goes_on(self):
        """What is muted too: who says a muted line is told by the talk round it (worker/lib/whosays.py)."""
        got = voices.everybody(self.CUES, [], "s3", [(10.5, 11.4)])
        self.assertEqual([(t["text"], t["near"], t["dash"], t["of"]) for t in got], [
            ("I will be home by six.", False, False, 1), ("Take the car.", True, False, 1),
            ("Now?", False, True, 2), ("Yes, now.", False, True, 2)])
        self.assertEqual([t["cap"] for t in got], [0, 1, 3, 3])
        self.assertEqual((got[1]["begin"], got[1]["end"], got[2]["begin"] < got[2]["end"] <= got[3]["begin"]), (10.0, 12.0, True))
        self.assertEqual([dict((k, t[k]) for k in ("a", "b", "text")) for t in got if not t["near"]],
                         voices.talk(self.CUES, [], "s3", [(10.5, 11.4)]))

    def test_a_film_with_no_subtitles_goes_by_its_transcript(self):
        words = [{"text": w, "start_cs": 100 + 30 * i, "end_cs": 125 + 30 * i, "prob": .9}
                 for i, w in enumerate("I will be home by six".split())]
        got = voices.talk([], words, "transcript", [])
        self.assertEqual([t["text"] for t in got], ["I will be home by six"])


class DecodeTests(unittest.TestCase):
    def test_the_dialogue_speaker_alone_through_the_mutes(self):
        cmd = voices.build_decode_command("ffmpeg", "film.mkv", 1, "5.1(side)", 6, [(2.0, 3.0)], "o.s16")
        chain = cmd[cmd.index("-af") + 1]
        self.assertIn("0:a:1", cmd)
        self.assertLess(chain.index("asetnsamples"), chain.index("volume="))     # before the gate
        self.assertLess(chain.index("volume="), chain.index("aresample"))        # and exact silence
        self.assertIn("pan=mono|c0=FC", chain)

    def test_a_track_with_no_dialogue_speaker_is_folded(self):
        chain = voices.build_decode_command("ffmpeg", "f", 0, "stereo", 2, [], "o")
        self.assertIn("channel_layouts=mono", chain[chain.index("-af") + 1])

    @unittest.skipUnless(os.path.exists(versions.FFMPEG), "needs ffmpeg")
    def test_the_worker_hears_the_film_on_the_pictures_clock(self):
        """A film whose sound starts half a second after its picture: a sample taken at 1 s is what
        is heard with the picture at 1 s (the track's "clock", pass2.run)."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        src, out = os.path.join(d, "s.mkv"), os.path.join(d, "o.s16")
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "color=s=64x64:r=24:d=3", "-itsoffset", "0.5", "-f", "lavfi", "-i",
                        "sine=f=300:r=48000:d=2", "-c:v", "ffv1", "-c:a", "pcm_s16le", src], check=True)
        clock = "aresample=async=1:first_pts=0,atrim=end=3.0"
        subprocess.run(voices.build_decode_command(versions.FFMPEG, src, 0, "mono", 1, [(1.0, 1.5)],
                                                   out, clock=clock), check=True)
        x = np.abs(np.fromfile(out, "<i2").astype(float))
        r = voices.SAMPLE_RATE
        self.assertEqual(x[:int(.48 * r)].max(), 0)
        self.assertGreater(x[int(.55 * r):int(.95 * r)].max(), 1000)
        self.assertEqual(x[int(1.02 * r):int(1.48 * r)].max(), 0)
        self.assertGreater(x[int(1.55 * r):int(2.4 * r)].max(), 1000)

    @unittest.skipUnless(os.path.exists(versions.FFMPEG), "needs ffmpeg")
    def test_a_swear_word_is_not_in_what_the_worker_can_hear(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        src, out = os.path.join(d, "s.wav"), os.path.join(d, "o.s16")
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "sine=f=300:r=48000:d=4,aformat=channel_layouts=mono,pan=5.1|FC=c0", src], check=True)
        subprocess.run(voices.build_decode_command(versions.FFMPEG, src, 0, "5.1", 6, [(1.0, 2.0)], out),
                       check=True)
        x = np.fromfile(out, "<i2").astype(float)
        r = voices.SAMPLE_RATE
        self.assertAlmostEqual(len(x) / r, 4.0, places=2)
        self.assertGreater(np.abs(x[int(.5 * r):int(.9 * r)]).max(), 1000)
        self.assertEqual(np.abs(x[int(1.02 * r):int(1.98 * r)]).max(), 0)

    @unittest.skipUnless(os.path.exists(versions.FFMPEG), "needs ffmpeg")
    def test_what_only_the_voiceprint_hears_is_a_file_of_its_own_with_nothing_else_in_it(self):
        """The film the voices are learned from stays silent there."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        src, out, who = os.path.join(d, "s.wav"), os.path.join(d, "o.s16"), os.path.join(d, "w.s16")
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "sine=f=300:r=48000:d=6,aformat=channel_layouts=mono", src], check=True)
        subprocess.run(voices.build_decode_command(versions.FFMPEG, src, 0, "mono", 1, [(1.0, 5.0)], out,
                                                   listen=([[2.0, 3.0], [3.5, 4.0]], who)), check=True)
        film, heard, r = np.fromfile(out, "<i2").astype(float), np.fromfile(who, "<i2").astype(float), voices.SAMPLE_RATE
        self.assertEqual(np.abs(film[int(1.02 * r):int(4.98 * r)]).max(), 0)
        self.assertEqual(len(film), len(heard))
        for a, b, there in ((0, 1.98, 0), (2.02, 2.98, 1), (3.02, 3.48, 0), (3.52, 3.98, 1), (4.02, 6, 0)):
            loudest = np.abs(heard[int(a * r):int(b * r)]).max()
            self.assertTrue(loudest > 1000 if there else loudest == 0, (a, b, loudest))


def answer(us, bad=(), offset=0):
    """A worker's answer: every line said for half a second, but those in `bad`."""
    out = []
    for u in us:
        ok = u["id"] not in bad
        out.append({"id": u["id"], "ok": ok, "why": "" if ok else "the words are not the line's",
                    "who": "voice 1", "lo": u["lo"], "hi": u["lo"] + 24000,
                    "offset": offset if ok else None,
                    "info": {"heard": u["text"], "like": .7, "seed": 0, "sample": [60.0, 65.0], "theirs": .8}})
        offset += 24000 if ok else 0
    return {"lines": out}


SENTENCE = {"id": "w0001", "a": 9.8, "b": 14.2, "line": "Put out the flipping light and the golly lamp.",
            "of": "abc", "gaps": [
                {"id": "w0001.1", "lo": 576000, "hi": 600000, "word": "flipping", "start_frame": 288, "end_frame": 300},
                {"id": "w0001.2", "lo": 648000, "hi": 672000, "word": "golly", "start_frame": 324, "end_frame": 336}]}


def spoken_words(gaps=SENTENCE["gaps"], heard=None, **k):
    """What the worker answers for the words (run_voice._gaps)."""
    return {"lines": [dict({"id": g["id"], "ok": True, "why": "", "who": None, "lo": g["lo"], "hi": g["hi"],
                            "offset": 24000 * i, "info": {"heard": heard or g["word"], "said": g["word"], "seed": 1,
                                                          "sample": [9.8, 14.2], "around": [470000, 681000]}}, **k)
                      for i, g in enumerate(gaps)]}


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row(1, 0, 48, "- You'd do that?\n- I would."), row(2, 96, 144, "Good."),
                     row(3, 200, 240, "It is not what we find"), row(4, 241, 280, "but what we keep.")]
        self.us = said(self.rows)

    def test_a_caption_is_not_printed_once_it_is_spoken(self):
        # The user's rule, 2026-12-28.
        lines = voices.settle(self.us, answer(self.us), 10 ** 6)
        self.assertTrue(all(l["ok"] for l in lines))
        self.assertEqual(voices.printed(self.rows, lines), [])

    def test_a_line_that_could_not_be_made_well_enough_keeps_its_caption(self):
        us = self.us
        lines = voices.settle(us, answer(us, bad=(us[2]["id"],)), 10 ** 6)
        self.assertEqual([r["id"] for r in voices.printed(self.rows, lines)], ["say0002"])
        self.assertEqual([l["why"] for l in lines if not l["ok"]], ["the words are not the line's"])

    def test_two_people_in_one_caption_are_both_heard_or_both_read(self):
        us = self.us
        lines = voices.settle(us, answer(us, bad=(us[1]["id"],)), 10 ** 6)
        self.assertEqual([l["ok"] for l in lines[:2]], [False, False])
        self.assertIn("say0001", [r["id"] for r in voices.printed(self.rows, lines)])

    def test_a_sentence_over_two_captions_takes_both_with_it(self):
        us = self.us
        self.assertEqual(us[3]["captions"], ["say0003", "say0004"])
        lines = voices.settle(us, answer(us, bad=(us[3]["id"],)), 10 ** 6)
        self.assertEqual([r["id"] for r in voices.printed(self.rows, lines)], ["say0003", "say0004"])

    def test_a_line_that_is_not_all_there_is_not_spoken(self):
        lines = voices.settle(self.us, answer(self.us), 24000 * 4 - 1)       # the file is cut short
        self.assertFalse(lines[-1]["ok"])
        self.assertTrue(lines[0]["ok"])

    def test_a_line_that_leaves_its_time_is_not_spoken(self):
        got = answer(self.us)
        got["lines"][2]["hi"] = self.us[2]["hi"] + 1
        self.assertFalse(voices.settle(self.us, got, 10 ** 6)[2]["ok"])
        got = answer(self.us)
        got["lines"][2]["lo"] = self.us[2]["lo"] - 1
        self.assertFalse(voices.settle(self.us, got, 10 ** 6)[2]["ok"])

    def test_a_line_that_could_be_heard_as_a_word_the_film_mutes_is_not_spoken(self):
        # The worker hears every line back; a listener's slip may still be a swear word's shape.
        got = answer(self.us)
        got["lines"][2]["info"] = {"heard": "Goddamn."}
        lx = lexicon.Lexicon()
        self.assertFalse(voices.settle(self.us, got, 10 ** 6, lx)[2]["ok"])
        got["lines"][2]["info"] = {"heard": "Good."}
        self.assertTrue(voices.settle(self.us, got, 10 ** 6, lx)[2]["ok"])
        # A word the edition leaves in the line is no slip.
        us = [dict(u, text="Oh, hell.") if i == 2 else u for i, u in enumerate(self.us)]
        got["lines"][2]["info"] = {"heard": "Oh, hell."}
        self.assertTrue(voices.settle(us, got, 10 ** 6, lx)[2]["ok"])

    def test_what_a_refused_line_was_heard_as_is_kept(self):
        """What came of the takes nobody hears is the only way to see why (the first film rendered)."""
        got = answer(self.us)
        got["lines"][2].update(ok=False, why="other words are heard in it", info={"tried": ["Food."]})
        one, two = voices.settle(self.us, got, 10 ** 6)[1:3]
        self.assertEqual((two["take"], two["failed"]), ({}, {"tried": ["Food."]}))
        self.assertNotIn("failed", one)

    def test_a_voice_learned_from_a_swear_word_nobody_muted_is_not_used(self):
        """Pulp Fiction, 2026-12-29: one had no subtitle, no tag and no place in the transcript. What the
        worker hears in a sample is the last to say so."""
        lx = lexicon.Lexicon()

        def ok(text, level):
            got = answer(self.us)
            got["lines"][2]["info"]["learned"] = [text]
            return voices.settle(self.us, got, 10 ** 6, lx, level)[2]
        self.assertEqual(ok("Oh, shit, man, what happened?", "PG")["why"], voices.LEARNED_FROM_A_SWEAR_WORD)
        self.assertTrue(ok("Oh, man, what happened?", "PG")["ok"])
        self.assertTrue(ok("What the hell happened?", "PG-13")["ok"])            # this level leaves it in the film
        self.assertFalse(ok("What the hell happened?", "G")["ok"])

    def test_a_line_nobody_answered_for_keeps_its_caption(self):
        got = answer(self.us)
        del got["lines"][2]
        lines = voices.settle(self.us, got, 10 ** 6)
        self.assertEqual((lines[2]["ok"], bool(lines[2]["why"])), (False, True))


class ShotTests(unittest.TestCase):
    """A picture may be made to fit the sound later (docs/NEW-AUDIO.md): the shots a piece touches, and
    whether each shows."""
    SHOTS = [[0, 100], [100, 180], [180, 400]]

    def test_the_shots_a_piece_touches(self):
        self.assertEqual(voices.shots_of(90, 120, self.SHOTS, []),
                         [{"first": 90, "last": 99, "picture": True}, {"first": 100, "last": 119, "picture": True}])
        self.assertEqual(voices.shots_of(100, 101, self.SHOTS, []), [{"first": 100, "last": 100, "picture": True}])

    def test_black_needs_no_mouth(self):
        got = voices.shots_of(90, 200, self.SHOTS, [(80, 150), (150, 181)])
        self.assertEqual([s["picture"] for s in got], [False, False, True])     # one frame of the last is black

    def test_a_film_without_shots_is_one(self):
        self.assertEqual(voices.shots_of(5, 9, None, None), [{"first": 5, "last": 8, "picture": True}])


class EnsureTests(unittest.TestCase):
    STREAM = {"channel_layout": "5.1", "channels": 6, "sample_rate": "48000"}

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.rows = [row(1, 24, 72, "Good evening."), row(2, 96, 144, "Is it?")]
        self.asked = []
        ok = mock.patch.object(voices, "model_ready", return_value=(True, ""))
        ok.start()
        self.addCleanup(ok.stop)
        spells = mock.patch.object(voices, "aligner", return_value=None)
        self.aligner = spells.start()
        self.addCleanup(spells.stop)
        hold = mock.patch.object(voices.card, "take", return_value=(voices.card.Hold(), ""))
        hold.start()
        self.addCleanup(hold.stop)

        self.decoded, self.there = [], []

        def decode(cmd, abort=None, **_k):
            self.decoded.append(cmd)
            for path in [c for c in cmd if c.endswith(".s16")]:
                with open(path, "wb") as f:
                    f.write(b"\1\0" * 1000)
            return voices.procs.Result(0, "", "")

        def work(spec_path, out, **_k):
            with open(spec_path) as f:
                spec = json.load(f)
            self.asked.append(spec)
            self.there.append(os.path.exists(spec.get("listen_to") or ""))
            self.assertTrue(os.path.exists(spec["film"]))
            # What the worker does (run_voice._begin): it goes on from an answer to this very
            # question, and adds its sound after what is there.
            doc = {"schema": 1, "key": spec["key"], "lines": []}
            if os.path.exists(out):
                with open(out) as f:
                    doc = json.load(f)
                self.assertEqual(doc["key"], spec["key"])
            had = dict((l["id"], l) for l in doc["lines"])
            self.began.append([u["text"] for u in spec["lines"] if u["id"] in had])
            at = sum(l["hi"] - l["lo"] for l in had.values() if l["ok"])
            with open(spec["sound"], "ab") as f:
                f.truncate(4 * at)
                for l in answer([u for u in spec["lines"] if u["id"] not in had], self.bad, at)["lines"]:
                    doc["lines"].append(l)
                    if l["ok"]:
                        self.made[0] += 1
                        f.write(np.full(24000, self.made[0], dtype="<f4").tobytes())
            with open(out, "w") as f:
                json.dump(doc, f)
            return True, out
        self.bad, self.began, self.made = (), [], [0]
        for name, fn in (("run_capture", decode),):
            p = mock.patch.object(voices.procs, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)
        self.timed = []

        def times(takes, folder, abort=None, **_k):
            for t in takes:
                with wave.open(t["wav"]) as w:
                    self.timed.append((t["text"], w.getframerate(), w.getnchannels(), w.getnframes()))
            return [[{"text": w, "start": .1, "end": .2, "score": -.1, "letters": []} for w in t["text"].split()]
                    for t in takes], None
        p = mock.patch.object(voices.wordplace, "times", side_effect=times)
        self.times = p.start()
        self.addCleanup(p.stop)
        self.worker = mock.patch.object(voices.worker, "run_voice", side_effect=work)
        self.work = self.worker.start()
        self.addCleanup(self.worker.stop)

    def test_when_each_word_is_said_is_kept(self):
        """docs/NEW-AUDIO.md: "closed lips on b, m and p first"."""
        self.bad = ("v0002",)
        rec, _info = self.ensure()
        self.assertEqual(self.timed, [("Good evening.", 48000, 1, 24000)])
        self.assertEqual([w["text"] for w in rec["lines"][0]["times"]], ["Good", "evening."])
        self.assertNotIn("times", rec["lines"][1])
        self.assertEqual([f for f in os.listdir(os.path.dirname(rec["path"])) if f not in ("voices.json", "voices.f32")], [])
        self.ensure()
        self.assertEqual(len(self.timed), 1)                    # an answer that is kept has them

    def test_a_voice_never_waits_for_it(self):
        for fault in ({"return_value": ([None, None], "the word aligner is not on this machine")},
                      {"side_effect": RuntimeError("no")}):
            self.setUp()
            self.times.side_effect = None
            self.times.configure_mock(**fault)
            rec, info = self.ensure()
            self.assertEqual((info["spoken"], info["why"]), (2, ""))
            self.assertEqual([l["times"] for l in rec["lines"]], [None, None])

    def test_a_stop_while_it_is_measured_is_no_answer_yet(self):
        """The lines were written down as done, without their times, and nobody measured them again."""
        abort, real = threading.Event(), self.times.side_effect

        def stopped(takes, folder, **k):
            abort.set()
            return [None] * len(takes), cancel.REASON
        self.times.side_effect = stopped
        self.assertEqual(self.ensure(abort=abort)[1]["why"], cancel.REASON)
        self.times.side_effect = real
        rec, info = self.ensure()
        self.assertEqual((info["spoken"], len(self.asked)), (2, 1))                # and nothing is said twice
        self.assertEqual([len(l["times"]) for l in rec["lines"]], [2, 2])

    def test_what_a_picture_would_need_to_follow_it_is_kept(self):
        rec, _info = self.ensure(shots=[[0, 30], [30, 500]], black=[(0, 30)])
        a = rec["lines"][0]
        self.assertEqual([(s["first"], s["picture"]) for s in a["shots"]], [(24, False), (30, True)])
        with open(rec["sound"], "rb") as f:
            f.seek(4 * a["offset"])
            x = f.read(4 * (a["hi"] - a["lo"]))
        self.assertEqual(a["sha256"], hashlib.sha256(x).hexdigest())
        rec, info = self.ensure(shots=[[0, 30], [30, 500]], black=[(0, 500)])      # and is never out of date
        self.assertTrue(info["kept"])
        self.assertEqual([s["picture"] for s in rec["lines"][0]["shots"]], [False, False])

    def ensure(self, rows=None, spans=((5.0, 6.0),), **k):
        return voices.ensure(self.rows if rows is None else rows, QUIET, RATE, "film.mkv", 0,
                             self.STREAM,
                             list(spans), [], k.pop("film", []), None, self.d, **k)

    def test_nobody_is_given_a_voice_where_somebody_young_is_in_it(self):
        """A line there stays a caption, a mute keeps the background, and no model gets any of its sound: not
        to say something, not to learn a voice from, not to tell who speaks."""
        more = [{"id": "m0001", "kind": voices.LONG, "captions": [], "start_frame": 240, "end_frame": 288,
                 "lo": 480000, "hi": 576000, "said": [10.0, 12.0], "text": "Stop right there."}]
        film = [{"start_cs": a, "end_cs": a + 300, "text": t, "track": "s1"} for a, t in (
            (1100, "I was never here."), (2000, "Nobody else was."), (3000, "Close the window."))]
        rec, info = self.ensure(rows=[row(1, 24, 72, "Good evening."), row(2, 96, 144, "Is it so?")], film=film,
                                longer=more, sentences=[SENTENCE], listen=[[10.0, 12.0], [20.0, 21.0]],
                                young=[(4.0, 15.0), (30.5, 31.0)])
        spec = self.asked[0]
        self.assertEqual([u["text"] for u in spec["lines"]], ["Good evening."])
        self.assertEqual((spec["sentences"], spec["listen"]), ([], [[20.0, 21.0]]))
        self.assertEqual([t["text"] for t in spec["talk"]], ["Nobody else was."])
        self.assertEqual(spec["never"], [[4.0, 15.0], [30.5, 31.0]])              # the worker's copy is silent there
        self.assertEqual([(l["text"], l["ok"], l["why"]) for l in rec["lines"]], [
            ("Good evening.", True, ""), ("Is it so?", False, voices.YOUNG), ("Stop right there.", False, voices.YOUNG)] + [
            (g["word"], False, voices.YOUNG) for g in SENTENCE["gaps"]])
        self.assertEqual([r["id"] for r in voices.printed([row(1, 24, 72, ""), row(2, 96, 144, "")], rec["lines"])], ["say0002"])
        self.assertIn("somebody young is in it", voices.line(info))

    def test_with_somebody_young_in_all_of_it_no_model_is_asked(self):
        rec, info = self.ensure(young=[(0.0, 60.0)])
        self.assertEqual((self.asked, self.decoded, info["spoken"]), ([], [], 0))
        self.assertEqual([l["why"] for l in rec["lines"]], [voices.YOUNG] * 2)

    def test_a_voice_made_before_that_was_known_is_not_kept(self):
        self.ensure()
        rec, _info = self.ensure(young=[(0.0, 3.5)])
        self.assertEqual([(l["ok"], l["why"]) for l in rec["lines"]], [(False, voices.YOUNG), (True, "")])
        self.ensure(young=[(0.0, 3.5), (61.0, 62.0)])                             # the other was learned at 60 to 65 s
        self.assertEqual(self.began[-1], [])
        self.assertTrue(self.ensure()[1]["spoken"] == 2 and self.ensure(young=[])[1]["kept"])

    def test_a_mute_and_not_a_scene_with_somebody_young_explains_a_word_that_was_heard(self):
        with mock.patch.object(voices, "hidden", return_value=[]) as hidden:
            self.ensure(young=[(4.0, 9.0)])
        self.assertEqual(hidden.call_args[0][1], [[5.0, 6.0]])

    def test_what_the_voiceprint_listens_to_is_kept_nowhere(self):
        more = [{"id": "m0001", "kind": voices.LONG, "captions": [], "start_frame": 240, "end_frame": 288,
                 "lo": 480000, "hi": 576000, "said": [10.0, 12.0], "text": "Stop right there."}]
        self.bad = ("m0001",)
        self.ensure(longer=more)
        self.assertNotIn("listen", self.asked[0])
        self.bad = ()
        rec, _info = self.ensure(longer=more, listen=[[10.0, 12.0]])
        cmd, spec = self.decoded[1], self.asked[1]
        self.assertEqual(spec["listen"], [[10.0, 12.0]])
        self.assertIn(spec["listen_to"], cmd)
        self.assertNotEqual(spec["listen_to"], spec["film"])
        self.assertTrue(self.there[1])
        self.assertFalse(os.path.exists(spec["listen_to"]))
        self.assertEqual(self.ensure(longer=more, listen=[[10.0, 12.0]])[1]["kept"], True)

    def test_the_lines_are_made_and_written_where_the_sound_step_looks(self):
        rec, info = self.ensure()
        self.assertEqual((info["spoken"], info["of"]), (2, 2))
        with open(os.path.join(self.d, "voice", "voices.json")) as f:
            kept = json.load(f)
        self.assertEqual([l["ok"] for l in kept["lines"]], [True, True])
        self.assertEqual((kept["rate"], kept["rev"]), (48000, voices.VOICE_REV))
        for key in ("id", "start_frame", "end_frame", "lo", "hi", "offset", "text", "who", "ok", "why"):
            self.assertIn(key, kept["lines"][0])
        self.assertTrue(os.path.exists(rec["sound"]))

    def test_the_films_own_sound_is_not_left_behind(self):
        self.ensure()
        self.assertEqual(sorted(f for f in os.listdir(os.path.join(self.d, "voice"))
                                if f.endswith(".s16")), [])

    def test_the_tracks_clock_goes_with_it(self):
        self.ensure()
        self.assertNotIn("-copyts", self.decoded[-1])
        with mock.patch.dict(self.STREAM, clock="CLOCK"):
            self.ensure(rows=[row(1, 24, 72, "Good night.")])
        self.assertIn("-copyts", self.decoded[-1])
        self.assertTrue(self.decoded[-1][self.decoded[-1].index("-filter_complex") + 1].startswith("[dec:0]CLOCK,"))

    def test_the_worker_is_told_the_time_of_every_swear_word_and_not_where_the_film_is(self):
        self.ensure()
        self.assertEqual(self.asked[0]["never"], [[5.0, 6.0]])
        self.assertNotIn("film.mkv", json.dumps(self.asked[0]))

    def test_a_moved_switch_for_silly_words_is_another_question(self):
        """And what is said in other words is said anew, what is said in the same ones stays."""
        plain, _info = self.ensure(level="PG")
        for own in ({"silly": None}, {"silly": False}):        # the level's own, said or not, is the same question
            rec, info = self.ensure(level="PG", **own)
            self.assertEqual((rec["key"], info["kept"]), (plain["key"], True))
        rows = [self.rows[0], row(2, 96, 144, "Is it a pickle?")]
        silly, info = self.ensure(level="PG", silly=True, rows=rows)
        self.assertNotEqual(silly["key"], plain["key"])
        self.assertEqual((info["kept"], self.began[-1]), (False, ["Good evening."]))
        self.assertNotEqual(self.ensure(level="PG", silly=True)[0]["key"], plain["key"])      # with the very same lines
        self.assertEqual(self.ensure(level="G", silly=True)[0]["key"], self.ensure(level="G")[0]["key"])

    def test_a_moved_wording_is_another_question(self):
        plain = self.ensure(level="PG")[0]["key"]
        self.assertEqual([self.ensure(level="PG", wording=w)[0]["key"] == plain for w in (None, "PG", "G", "PG-13")],
                         [True, True, False, False])

    def test_other_kinds_of_words_muted_are_another_question(self):
        plain = self.ensure(level="PG")[0]["key"]
        self.assertEqual([self.ensure(level="PG", mutes=m)[0]["key"] == plain for m in (
            None, ["strong", "god"], ["god", "strong"], ["god", "mild", "strong"], [])], [True, True, True, False, False])

    def test_which_words_are_muted_is_asked_of_the_plan(self):
        """A word switched by hand was judged by the level: at PG a voice could be learned from one muted by hand."""
        by_hand = lambda action: {"rule": 1, "groups": {"word:hell": action, "word:shit": action}, "tags": {}}
        for word, level, plan, spoken_ in (("hell", "PG", None, True), ("hell", "PG", by_hand("mute"), False),
                                           ("shit", "PG", None, False), ("shit", "PG", by_hand("keep"), True)):
            self.learned = {"learned": ["Oh %s, the rope is gone." % word]}
            rec, _info = self.words(level=level, plan=plan)
            self.assertEqual([l["ok"] for l in rec["lines"]], [spoken_] * 2, (word, plan))

    def test_a_word_switched_by_hand_is_another_question(self):
        plain = self.ensure(level="PG")[0]["key"]
        same = {"rule": 1, "groups": {"word:hell": "keep"}, "tags": {}}          # as the level has it
        other = {"rule": 1, "groups": {"word:hell": "mute"}, "tags": {}}
        self.assertEqual([self.ensure(level="PG", plan=p)[0]["key"] == plain for p in ({}, same, other)], [True, True, False])

    def test_the_model_that_lifts_a_voice_from_the_music_is_used_where_it_is(self):
        for ready, want in (((True, ""), voices.soundfill.MODEL_DIR), ((False, "none"), None)):
            with mock.patch.object(voices.soundfill, "model_ready", return_value=ready):
                self.ensure(rows=[row(1, 24, 72, "Good %s." % want)])
            self.assertEqual(self.asked[-1]["separator"], want)

    def test_the_model_that_knows_letters_is_used_where_it_is(self):
        """Its answer is another one: a word is chosen and proved by them (worker/lib/byletters.py)."""
        plain = self.ensure()[0]["key"]
        self.aligner.return_value = "/models/aligner"
        self.assertNotEqual(self.ensure()[0]["key"], plain)
        self.assertEqual([a["aligner"] for a in self.asked], [None, "/models/aligner"][:len(self.asked)])

    def test_a_clean_word_nobody_knows_the_letters_of_is_made_again(self):
        """One in ten of a film was asked for with a word its listener had made up beside it."""
        self.words(level="PG")
        self.aligner.return_value = "/models/aligner"
        self.learned = {"letters": [-.1], "whole": True}
        rec, info = self.words(level="PG")
        self.assertEqual((len(self.asked), info["kept"], [l["take"]["letters"] for l in rec["lines"]]), (2, False, [[-.1]] * 2))
        self.words(level="PG", avoid=[(500.0, 510.0)])                          # another question, the same words
        self.assertEqual(len(self.asked), 2)

    def test_each_level_keeps_its_own(self):
        """G, PG and PG-13 say different words (docs/NEW-AUDIO.md)."""
        for level in ("G", "PG"):
            rec, _info = self.ensure(level=level)
            self.assertEqual(rec["sound"], os.path.join(self.d, "voice", level, "voices.f32"))
        self.assertEqual(self.ensure(level="G")[1]["kept"], True)

    def _sounds(self, rec):
        y = np.fromfile(rec["sound"], dtype="<f4")
        return dict((l["text"], y[l["offset"]:l["offset"] + l["hi"] - l["lo"]].tolist())
                    for l in rec["lines"] if l["ok"])

    def test_a_take_that_passed_is_kept_when_another_line_changes(self):
        """docs/NEW-AUDIO.md: a new render uses it again, sample for sample."""
        first = self._sounds(self.ensure()[0])
        rec, _info = self.ensure(rows=[row(1, 10, 20, "Hush."), row(2, 24, 72, "Good evening."),
                                       row(3, 96, 144, "Was it?")])
        self.assertEqual(self.began[-1], ["Good evening."])
        self.assertEqual(self._sounds(rec)["Good evening."], first["Good evening."])

    def test_a_take_is_not_kept_when_who_speaks_was_asked_of_another_stretch(self):
        cues = [{"track": "s1", "start_cs": 100, "end_cs": 300, "text": "-Good evening.\n-Yes. Yes."}]
        heard = [{"text": t, "start_cs": a, "end_cs": b} for t, a, b in (("Good", 100, 140), ("evening.", 140, 200), ("Yeah.", 200, 300))]
        self.ensure()
        ask = lambda **k: voices.ensure(self.rows, QUIET, RATE, "film.mkv", 0, self.STREAM, [(5.0, 6.0)], cues, heard, "s1", self.d, **k)
        rec, _info = ask()
        self.assertEqual(self.began[-1], ["Is it?"])           # one person's caption is what it was
        self.assertEqual(rec["lines"][0]["turn"], [1.0, 2.0])
        n, was = len(self.asked), self._sounds(rec)
        again, _info = ask(level=None, avoid=[(500.0, 510.0)])
        self.assertEqual(len(self.asked), n)                   # and then both stay
        self.assertTrue(self._sounds(again) == was)

    def test_a_line_whose_sample_was_never_held_against_who_speaks_there_is_said_again(self):
        """Before 2026-12-29 nobody asked, and it may be somebody else's. A clean word is learned from its own line."""
        rec, _info = self.ensure()
        doc = voices._load(rec["path"])
        doc["lines"][0]["take"].pop("theirs")
        doc["key"] = None
        voices._save(rec["path"], doc)
        self.ensure()
        self.assertEqual(self.began[-1], ["Is it?"])

    def test_a_take_is_not_kept_for_another_text_time_or_model(self):
        self.ensure()
        self.ensure(rows=[row(1, 25, 72, "Good evening."), row(2, 96, 144, "Is it so?")])
        self.assertEqual(self.began[-1], [])
        self.ensure()                                          # the first two lines again
        with mock.patch.object(voices, "identity", return_value="another/r1"):
            self.ensure(rows=self.rows[:1])                    # one of them, by another model
        self.assertEqual(self.began[-1], [])
        self.ensure()
        asked = len(self.asked)
        self.assertEqual(self.ensure(rows=self.rows[:1])[1]["spoken"], 1)
        self.assertEqual(len(self.asked), asked)               # and by the same one it is kept, and nobody asked

    def test_a_take_whose_sample_touches_a_word_muted_since_is_made_again(self):
        """Nothing from the time of a swear word is ever used."""
        self.ensure()
        self.ensure(spans=((5.0, 6.0), (60.0, 60.4)))          # the sample is 60 to 65 s
        self.assertEqual(self.began[-1], [])
        self.ensure(spans=((5.0, 6.0), (60.0, 60.4), (90.0, 91.0)))
        self.assertEqual(self.began[-1], [])

    learned = {}
    elsewhere = {}

    def words(self, sentence=SENTENCE, **k):
        """ensure for a film with nothing to say but a sentence's words."""
        real = self.work.side_effect

        def work(spec_path, out, **kk):
            with open(spec_path) as f:
                self.asked.append(json.load(f))
            with open(out) as f:
                doc = json.load(f)
            had = set(l["id"] for l in doc["lines"])
            self.began.append(sorted(had))
            new = [g for g in sentence["gaps"] if g["id"] not in had]
            with open(self.asked[-1]["sound"], "ab") as f:
                for i, l in enumerate(spoken_words(new)["lines"]):
                    self.made[0] += 1
                    l["info"].update(self.learned)
                    if l["id"] in self.asked[-1].get("elsewhere", ()):
                        l.update(self.elsewhere)
                    doc["lines"].append(dict(l, offset=24000 * (len(had) + i)))
                    f.write(np.full(24000, self.made[0], dtype="<f4").tobytes())
            with open(out, "w") as f:
                json.dump(doc, f)
            return True, out
        self.work.side_effect = work
        try:
            return self.ensure(rows=[], sentences=[sentence], spans=((12.0, 12.5), (13.5, 14.0)), **k)
        finally:
            self.work.side_effect = real

    def test_the_worker_gets_every_turn_of_the_film(self):
        film = [{"start_cs": a, "end_cs": a + 300, "text": t, "track": "s1"} for a, t in (
            (1100, "I was never here."), (2000, "Nobody else was."))]
        self.words(film=film)
        self.assertEqual([(t["text"], t["near"]) for t in self.asked[-1]["turns"]],
                         [("I was never here.", True), ("Nobody else was.", False)])

    def test_a_voice_learned_beside_a_swear_word_is_learned_elsewhere(self):
        """A swear word nobody muted is heard beside the mute: nothing may be learned there, and the same person
        speaks elsewhere. It is asked for once, and the sound of the first answer goes nowhere."""
        self.learned = {"learned": ["Pull the fucking rope."]}
        self.elsewhere = {"info": {"heard": "golly", "said": "golly", "seed": 1, "sample": [60.0, 65.0],
                                   "learned": ["We go down to the river."], "around": [1, 2]}}
        rec, info = self.words(level="PG")
        self.assertEqual([a.get("elsewhere") for a in self.asked], [None, ["w0001.1", "w0001.2"]])
        self.assertEqual((info["words"]["spoken"], self.began), (2, [[], []]))
        self.assertEqual([l["take"]["sample"] for l in rec["lines"]], [[60.0, 65.0]] * 2)
        self.words(level="PG")
        self.assertEqual(len(self.asked), 2)

    def test_a_voice_that_cannot_be_learned_elsewhere_either_keeps_its_reason(self):
        self.learned = {"learned": ["Pull the fucking rope."]}
        self.elsewhere = {"ok": False, "offset": None, "why": "it is not certain who says it", "info": {}}
        rec, _info = self.words(level="PG")
        self.assertEqual([(l["ok"], l["why"]) for l in rec["lines"]], [(False, voices.LEARNED_FROM_A_SWEAR_WORD)] * 2)
        self.words(level="PG", avoid=[(500.0, 510.0)])                           # and it stands
        self.assertEqual(len(self.asked), 2)

    def test_a_film_with_nothing_but_words_to_say_says_them(self):
        rec, info = self.words()
        self.assertEqual((info["of"], info["words"]["spoken"]), (0, 2))
        self.assertEqual(self.asked[-1]["sentences"], [SENTENCE])
        self.assertEqual([(l["kind"], l["frames"]) for l in rec["lines"]], [("word", [288, 300]), ("word", [324, 336])])

    def test_a_word_is_kept_while_its_sentence_is_the_same(self):
        """Its sentence lies round a mute, its own: that is no reason to make it again."""
        first = self._sounds(self.words()[0])
        rec, _info = self.words(level=None, avoid=[(500.0, 510.0)])          # another question
        self.assertEqual((len(self.asked), self._sounds(rec)), (1, first))
        self.words(dict(SENTENCE, of="abd"))
        self.assertEqual(self.began[-1], [])

    # The last listen (lastlisten.judge): a made voice that sounds like a listed word in the finished sound.
    @staticmethod
    def refusal(rec, text, drop=False):
        l, = [l for l in rec["lines"] if l["text"] == text]
        return {"sha256": l["sha256"], "text": text, "lo": l["lo"], "heard": "a swear word", "drop": drop}

    def test_a_refused_take_is_made_anew_and_the_others_stay(self):
        first = self.ensure()[0]
        no = [self.refusal(first, "Is it?")]
        rec, info = self.ensure(refused=no)
        self.assertEqual((self.began[-1], info["spoken"]), (["Good evening."], 2))
        self.assertEqual(self.asked[-1]["anew"], {first["lines"][1]["id"]: 1})        # with other seeds
        had, now = self._sounds(first), self._sounds(rec)
        self.assertEqual(now["Good evening."], had["Good evening."])
        self.assertNotEqual(rec["lines"][1]["sha256"], no[0]["sha256"])
        self.assertEqual((self.ensure(refused=no)[1]["kept"], len(self.asked)), (True, 2))
        self.ensure(refused=no + no + [self.refusal(rec, "Is it?")])                  # each take once
        self.assertEqual(self.asked[-1]["anew"], {first["lines"][1]["id"]: 2})

    def test_a_dropped_one_is_left_out_and_nobody_is_asked(self):
        first = self.ensure()[0]
        rec, info = self.ensure(refused=[self.refusal(first, "Is it?", drop=True)])
        self.assertEqual((len(self.asked), len(self.decoded)), (1, 1))
        self.assertEqual([(l["ok"], l["why"]) for l in rec["lines"]], [(True, ""), (False, voices.LIKE_A_LISTED_WORD)])
        self.assertEqual(self._sounds(rec), {"Good evening.": self._sounds(first)["Good evening."]})
        self.assertEqual([r["text"] for r in voices.printed(self.rows, rec["lines"])], ["Is it?"])
        self.assertEqual(self.ensure()[1]["spoken"], 1)            # the same edition, rendered again
        self.assertEqual(len(self.asked), 1)

    def test_nothing_refused_is_the_question_as_it_was(self):
        self.ensure()
        for refused in (None, []):
            self.assertTrue(self.ensure(refused=refused)[1]["kept"])
        self.assertEqual(self.asked[-1]["anew"], {})

    def test_the_same_take_does_not_pass_a_second_time(self):
        first = self.ensure()[0]
        self.made[0] -= 1                                           # the worker's stand-in makes it again
        rec, _info = self.ensure(refused=[self.refusal(first, "Is it?")])
        self.assertEqual([(l["ok"], l["why"]) for l in rec["lines"]], [(True, ""), (False, voices.LIKE_A_LISTED_WORD)])

    def test_a_refusal_that_does_not_say_where_costs_no_other_line(self):
        """Whatever comes in, the other lines keep their voices."""
        first = self.ensure()[0]
        rec, info = self.ensure(refused=[dict(self.refusal(first, "Is it?"), lo=None), {"sha256": None}])
        self.assertEqual((rec is not None, info["why"], rec["lines"][0]["ok"]), (True, "", True))
        self.assertEqual(self._sounds(rec)["Good evening."], self._sounds(first)["Good evening."])

    def test_a_word_is_refused_by_itself_and_not_its_sentence(self):
        first = self.words()[0]
        rec, _info = self.words(refused=[dict(self.refusal(first, first["lines"][1]["text"]))])
        self.assertEqual((self.began[-1], self.asked[-1]["anew"]), (["w0001.1"], {"w0001.2": 1}))
        self.assertEqual(rec["lines"][0]["sha256"], first["lines"][0]["sha256"])

    def test_what_could_not_be_said_is_not_tried_again_for_the_same_question(self):
        """120 words of Pulp Fiction have no voice: eight minutes in every round of the last listen."""
        self.bad = ("v0002",)
        first = self.ensure()[0]
        self.assertEqual([l["ok"] for l in first["lines"]], [True, False])
        rec, _info = self.ensure(refused=[self.refusal(first, "Good evening.")])
        self.assertEqual(self.began[-1], ["Is it?"])
        self.assertEqual(rec["lines"][1]["why"], first["lines"][1]["why"])
        self.ensure(spans=((5.0, 6.5),))                            # another question
        self.assertNotIn("Is it?", self.began[-1])

    def test_an_answer_by_other_rules_is_asked_again_once_whatever_it_was(self):
        """Drive's three words, refused before a word could be known as only thought of, stood for good. And
        so did whatever else the new rules would have let through: only a line's answer hung on them."""
        self.learned = {"learned": ["Pull the fucking rope."]}
        self.elsewhere = {"ok": False, "offset": None, "why": "it is not certain who says it"}
        with mock.patch.object(voices, "SETTLED", voices.SETTLED - 1):
            self.words(level="PG")
        for n, asked in enumerate((4, 4, 4)):                                    # each of them once more, elsewhere
            self.words(level="PG", avoid=[(500.0 + n, 510.0)])
            self.assertEqual(len(self.asked), asked)
        us = voices.word_lines([SENTENCE])
        old = {"identity": "i", "lines": [dict(u, ok=False, why="other words are heard in it") for u in us]}
        self.assertEqual(voices.standing(us, old, "i", False), {})                # of an engine that wrote no such note
        self.assertEqual(len(voices.standing(us, dict(old, settled=voices.SETTLED), "i", False)), len(us))

    def test_an_answer_that_stands_keeps_what_was_heard_and_who_speaks(self):
        """It is all there is to judge it by again, and the last listen goes round up to three times."""
        self.learned = {"learned": ["Pull the fucking rope."], "learned_at": [[10, 11.9]]}
        first = self.words(level="PG")[0]["lines"]
        self.assertEqual([(l["why"], bool(l["failed"])) for l in first], [(voices.LEARNED_FROM_A_SWEAR_WORD, True)] * 2)
        doc = voices._load(os.path.join(self.d, "voice", "PG", "voices.json"))
        for l in doc["lines"]:
            l["who"] = 3
        voices._save(os.path.join(self.d, "voice", "PG", "voices.json"), doc)
        for n in range(2):                                                       # two more rounds
            rec, _info = self.words(level="PG", avoid=[(500.0 + n, 510.0)])
            self.assertEqual([(l["why"], l["failed"], l["who"]) for l in rec["lines"]],
                             [(l["why"], l["failed"], 3) for l in first])
        self.assertEqual(len(self.asked), 2)                                     # and once more for a voice from elsewhere

    def test_the_words_of_the_film_say_which_swear_word_was_only_thought_of(self):
        """And an answer judged before they were asked is looked at again, its good takes as they are."""
        film = [{"text": "fucking", "start_cs": 1210.0, "end_cs": 1240.0, "placed": True}]
        k = {"film": film, "level": "PG"}
        self.learned = {"learned": ["Pull the fucking rope."]}
        with mock.patch.object(voices, "SETTLED", 1):
            self.assertEqual([l["ok"] for l in self.words(**k)[0]["lines"]], [False, False])
        self.learned["learned_at"] = [[10, 11.9]]
        rec, info = self.words(**k)
        self.assertEqual(([l["ok"] for l in rec["lines"]], info["kept"]), ([True, True], False))
        with mock.patch.object(voices, "SETTLED", voices.SETTLED + 1):
            again, info = self.words(**k)
        self.assertEqual((len(self.asked), info["kept"], self._sounds(again)), (3, False, self._sounds(rec)))

    def test_the_times_of_a_kept_take_are_kept(self):
        first = self.ensure()[0]
        rec, _info = self.ensure(refused=[self.refusal(first, "Is it?")])
        self.assertEqual([t[0] for t in self.timed], ["Good evening.", "Is it?", "Is it?"])
        self.assertEqual(rec["lines"][0]["times"], first["lines"][0]["times"])

    def test_a_stop_in_the_middle_goes_on_from_there(self):
        real = self.work.side_effect

        def stopped(spec_path, out, **k):
            real(spec_path, out, **k)
            with open(out) as f:
                doc = json.load(f)
            with open(out, "w") as f:
                json.dump(dict(doc, lines=doc["lines"][:1]), f)
            return False, cancel.REASON
        self.work.side_effect = stopped
        self.assertEqual(self.ensure()[1]["why"], cancel.REASON)
        self.work.side_effect = real
        self.assertEqual(self.ensure()[1]["spoken"], 2)
        self.assertEqual(self.began[-1], ["Good evening."])

    def test_the_prints_of_the_film_wait_for_the_next_worker_and_leave_with_the_last(self):
        real, had = self.work.side_effect, []

        def stopped(spec_path, out, **k):
            real(spec_path, out, **k)
            with open(spec_path) as f:
                had.append(json.load(f)["prints"])
            if len(had) == 1:
                with open(had[0], "wb") as f:
                    f.write(b"prints")
                return False, cancel.REASON
            had.append(os.path.exists(had[0]))
            return True, out
        self.work.side_effect = stopped
        self.assertEqual(self.ensure()[1]["why"], cancel.REASON)
        self.assertTrue(os.path.exists(had[0]))
        with open(os.path.join(os.path.dirname(had[0]), "said.json"), "r+") as f:
            doc = json.load(f)
            f.seek(0), f.truncate()
            json.dump(dict(doc, lines=doc["lines"][:1]), f)
        self.assertEqual(self.ensure()[1]["spoken"], 2)
        self.assertEqual((had[1], had[2]), (had[0], True))
        self.assertFalse(os.path.exists(had[0]))

    def test_a_worker_that_dies_costs_the_lines_it_had_not_made(self):
        """2026-12-29: 59 good lines of 66 were thrown away with the one it died on. The lines that
        are missing are asked for again by the next render, and those alone."""
        real = self.work.side_effect

        def dies(spec_path, out, **k):
            real(spec_path, out, **k)
            with open(out) as f:
                doc = json.load(f)
            with open(out, "w") as f:
                json.dump(dict(doc, lines=doc["lines"][:1]), f)
            return False, "it broke"
        self.work.side_effect = dies
        rec, info = self.ensure()
        self.assertEqual((info["why"], info["spoken"], info["of"]), ("", 1, 2))
        self.assertEqual(list(info["left"].values()), [1])
        self.assertIn("it broke", list(info["left"])[0])
        self.assertEqual([l["ok"] for l in rec["lines"]], [True, False])
        self.work.side_effect = real
        rec, info = self.ensure()
        self.assertEqual((info["spoken"], info["kept"]), (2, False))
        self.assertEqual(self.began[-1], ["Good evening."])

    def test_a_line_that_only_broke_is_asked_for_again(self):
        """A full disk or a listener that died says nothing about the line, and the answer it stood in was
        taken for the last word on it."""
        real = self.work.side_effect

        def breaks(why):
            def work(spec_path, out, **k):
                got = real(spec_path, out, **k)
                with open(out) as f:
                    doc = json.load(f)
                for l in doc["lines"]:
                    if not l["ok"]:
                        l["why"] = why
                with open(out, "w") as f:
                    json.dump(doc, f)
                return got
            return work
        self.bad, self.work.side_effect = ("v0002",), breaks(voices.BROKE + ": no space left")
        rec, info = self.ensure()
        self.assertEqual((info["spoken"], rec["lines"][1]["ok"]), (1, False))
        self.bad, self.work.side_effect = (), real
        rec, info = self.ensure()
        self.assertEqual((info["spoken"], info["kept"]), (2, False))
        self.assertEqual(self.began[-1], ["Good evening."])                  # the good one is not made anew
        # And what the worker could not say well enough is the answer.
        self.setUp()
        self.bad = ("v0002",)
        self.ensure()
        self.assertTrue(self.ensure()[1]["kept"])

    def test_a_take_is_the_sound_that_was_written_down_or_none(self):
        """A stop between the two files: the sound is already the next one's, and voices.json still says where
        each line was in the old. Another line stood in that place."""
        rec, _info = self.ensure()
        was = [l["sha256"] for l in rec["lines"]]
        with open(rec["sound"], "rb") as f:
            y = f.read()
        half = len(y) // 2
        for rows, spoken_, anew in ((None, 2, 2), ([row(1, 24, 72, "Good evening."), row(2, 96, 144, "Was it?")], 2, 2)):
            with open(rec["path"], "w") as f:
                json.dump({k: v for k, v in rec.items() if k not in ("path", "sound")}, f)
            with open(rec["sound"], "wb") as f:
                f.write(y[half:] + y[:half])
            made = self.made[0]
            got, info = self.ensure(rows)
            self.assertEqual((info["spoken"], info["kept"], self.made[0] - made), (spoken_, False, anew))
            self.assertNotIn(got["lines"][0]["sha256"], was)

    def test_a_worker_that_dies_before_its_first_line_leaves_the_captions(self):
        self.work.side_effect = lambda *a, **k: (False, "it broke")
        rec, info = self.ensure()
        self.assertEqual((rec, info["why"]), (None, "it broke"))

    def test_what_a_later_picture_needs_of_a_line_is_written_down(self):
        rec, _info = self.ensure()
        l = rec["lines"][0]
        self.assertEqual(l["frames"], [24, 24 + 12])                       # half a second
        self.assertEqual((l["take"]["seed"], l["take"]["sample"]), (0, [60.0, 65.0]))
        self.assertEqual(rec["level"], None)

    def test_the_same_lines_of_the_same_film_are_not_made_again(self):
        self.ensure()
        rec, info = self.ensure()
        self.assertEqual((len(self.asked), info["spoken"], info["kept"]), (1, 2, True))
        self.ensure(rows=[row(1, 24, 72, "Good night.")])
        self.assertEqual(len(self.asked), 2)

    def test_another_mute_is_another_question(self):
        """And has the same takes, where they are still the answer (keepable)."""
        first = self.ensure()[0]
        rec, info = self.ensure(spans=((5.0, 6.5),))
        self.assertNotEqual(rec["key"], first["key"])
        self.assertEqual((info["kept"], self._sounds(rec), len(self.asked)), (False, self._sounds(first), 1))
        self.ensure(spans=((5.0, 6.5), (64.0, 64.5)))                         # their sample has a mute in it
        self.assertEqual(len(self.asked), 2)

    def test_without_the_model_everything_is_as_it_was(self):
        with mock.patch.object(voices, "model_ready", return_value=(False, "no model")):
            rec, info = self.ensure()
        self.assertEqual((rec, info["why"], self.asked), (None, "no model", []))

    def test_a_worker_that_fails_costs_nothing_but_the_voices(self):
        self.work.side_effect = lambda *_a, **_k: (False, "it broke")
        rec, info = self.ensure()
        self.assertEqual((rec, info["why"]), (None, "it broke"))
        self.assertEqual([f for f in os.listdir(os.path.join(self.d, "voice")) if f.endswith(".s16")], [])

    def test_a_cancel_is_a_cancel(self):
        self.work.side_effect = lambda *_a, **_k: (False, cancel.REASON)
        self.assertEqual(self.ensure()[1]["why"], cancel.REASON)

    def test_a_film_with_nothing_to_say_asks_nobody(self):
        rec, info = self.ensure(rows=[])
        self.assertEqual((rec, info["of"], self.asked), (None, 0, []))

    def test_a_session_that_takes_the_card_has_the_lines_asked_for_again(self):
        real, turns = self.work.side_effect, [0]

        def once(*a, **k):
            turns[0] += 1
            return (False, voices.procs.GAVE_WAY) if turns[0] == 1 else real(*a, **k)
        self.work.side_effect = once
        self.assertEqual(self.ensure()[1]["spoken"], 2)


class WordRowTests(unittest.TestCase):
    """A clean word in its mute: no mute is to be left empty (the user's rule, 2026-12-28)."""

    def settled(self, got=None, size=48000):
        return voices.settle(voices.word_lines([SENTENCE]), got or spoken_words(), size, lexicon.Lexicon())

    def test_a_word_is_a_line_of_its_own_kind_with_the_place_of_its_sentence(self):
        one, two = self.settled()
        self.assertEqual((one["kind"], one["ok"], one["text"], one["captions"]), ("word", True, "flipping", []))
        self.assertEqual((one["lo"], one["hi"], one["around"]), (576000, 600000, [470000, 681000]))
        self.assertEqual(two["offset"], 24000)

    def test_a_line_is_of_the_other_kind(self):
        us = said([row(1, 0, 48, "Good.")])
        self.assertEqual([l["kind"] for l in voices.settle(us, answer(us), 10 ** 6)], ["line"])

    def test_a_word_that_does_not_fill_its_mute_or_is_heard_as_another_is_not_said(self):
        for bad in (spoken_words(hi=599000), spoken_words(lo=576001), spoken_words(heard="fucking")):
            self.assertFalse(self.settled(bad)[0]["ok"])

    def test_a_word_may_go_on_to_the_end_of_one_its_mute_cut_in_half(self):
        """The film's own half is silent then, so all of it is in the mute as the sound has it (widened)."""
        most = int(voices.OVER_S * voices.RATE)
        one, two = self.settled(spoken_words(hi=600000 + most), 10 ** 6)
        self.assertEqual((one["ok"], one["lo"], one["hi"], one["mute"]), (True, 576000, 600000 + most, [576000, 600000]))
        self.assertNotIn("mute", two)
        self.assertTrue(self.settled(spoken_words(lo=576000 - most), 10 ** 6)[0]["ok"])
        for bad in (spoken_words(hi=600001 + most), spoken_words(lo=575999 - most), spoken_words(lo=575000, hi=599999)):
            self.assertEqual(self.settled(bad, 10 ** 6)[0]["why"], "it does not fit its time")
        us = said([row(1, 0, 48, "Good.")])                                      # a line has the room it has
        got = answer(us)
        got["lines"][0]["hi"] = us[0]["hi"] + 1
        self.assertFalse(voices.settle(us, got, 10 ** 7)[0]["ok"])

    def test_such_a_word_is_known_again_by_its_mute(self):
        us = voices.word_lines([SENTENCE])
        r = self.settled(spoken_words(lo=570000), 10 ** 6)[0]
        r["take"]["sample"] = [1.0, 2.0]
        old = {"identity": "i", "lines": [r]}
        self.assertEqual(voices.keepable(us, old, "i", []), [(us[0], r)])
        self.assertEqual(voices.keepable([dict(us[0], hi=599000)], old, "i", []), [])
        refused = [{"text": r["text"], "lo": r["lo"], "sha256": "x"}]             # by the last listen
        self.assertEqual(voices.turned_down(us, refused), ({us[0]["id"]: 1}, set()))

    SPANS = [(12.0, 12.5), (13.5, 14.0), (20.0, 21.0)]

    def test_the_mutes_of_the_sound_go_as_far_as_what_is_said_in_them(self):
        rows = self.settled(spoken_words(lo=570000, hi=604800), 10 ** 6)
        longer = [(11.875, 12.6)] + self.SPANS[1:]
        self.assertEqual(voices.widened(self.SPANS, {"lines": rows}), longer)
        for rec in (None, {"lines": self.settled()}, {"lines": [dict(r, ok=False) for r in rows]}):
            self.assertEqual(voices.widened(self.SPANS, rec), self.SPANS)                    # not by a hair
        # Two words in one mute: it grows only where the word at that end does.
        self.assertEqual(voices.widened([(11.9, 12.55)], {"lines": rows}), [(11.875, 12.6)])
        self.assertEqual(voices.widened([(11.8, 12.7)], {"lines": rows}), [(11.8, 12.7)])

    def test_a_mute_never_grows_into_another(self):
        """Each keeps its row and its place: the fill record and the gate go by them."""
        rows = self.settled(spoken_words(hi=609600), 10 ** 6)                                # to 12.7 s
        for there in ((12.7, 13.0), (12.6, 13.0)):
            spans = [self.SPANS[0], there]
            self.assertEqual(voices.widened(spans, {"lines": rows}), spans)
            self.assertEqual(voices.widened(self.SPANS, {"lines": rows}, [there]), self.SPANS)
        self.assertEqual(voices.widened([self.SPANS[0], (12.71, 13.0)], {"lines": rows}), [(12.0, 12.7), (12.71, 13.0)])

    @staticmethod
    def made(spans, lines, *sounds):
        """The record of a track with these mutes, lines [(lo, hi, why)] and made sound [(lo, hi)], in seconds."""
        at = lambda *t: [int(round(x * voices.RATE)) for x in t]
        return {"rate": voices.RATE, "gaps": [{"span": list(s), "at": at(*s), "filled": s in sounds, "why": ""} for s in spans],
                "beds": [{"scene": None, "voice": "w", "at": at(*s), "filled": True} for s in sounds if s not in spans],
                "scenes": [], "lines": [dict(zip(("lo", "hi"), at(a, b)), id="w", why=why) for a, b, why in lines]}

    def test_which_mutes_a_track_was_made_with(self):
        longer, line = [(12.0, 12.7)] + self.SPANS[1:], (12.0, 12.7, "")
        as_made = lambda *k: voices.made_with(self.SPANS, self.made(*k))
        self.assertEqual(voices.made_with(self.SPANS, None), self.SPANS)
        self.assertEqual(as_made(longer, [line], longer[0]), longer)
        self.assertTrue(all(isinstance(s, tuple) for s in as_made(longer, [line], longer[0])))
        self.assertEqual(as_made(self.SPANS, []), self.SPANS)
        # Longer for no reason, or by more than a word: the record is not of these mutes.
        for spans, lines, sounds in ((longer, [], []), (longer, [(12.0, 12.7, "nobody hears it")], [longer[0]]),
                                     (longer, [line], [(12.0, 12.4)]), (longer, [(12.0, 12.6, "")], [longer[0]]),
                                     ([(12.0, 12.9)] + longer[1:], [(12.0, 12.9, "")], [(12.0, 12.9)]),
                                     ([(12.0, 12.4)] + longer[1:], [line], [(12.0, 12.4)]), (longer[:2], [line], [longer[0]])):
            self.assertEqual(as_made(spans, lines, *sounds), self.SPANS)

    def test_a_word_the_track_does_not_say_takes_its_longer_mute_with_it(self):
        got = spoken_words()
        got["lines"][0]["hi"] = 609600
        rows = self.settled(got, 10 ** 6)
        rec, longer = {"lines": rows, "sound": "/v"}, [(12.0, 12.7)] + self.SPANS[1:]
        lines = lambda why: [(12.0, 12.7, why), (13.5, 14.0, "")]
        said = self.made(longer, lines(""), longer[0], longer[1])
        said["lines"][0]["id"], said["lines"][1]["id"] = (r["id"] for r in rows)
        self.assertIs(voices.only_spoken(rec, said), rec)
        self.assertIs(voices.only_spoken(rec, None), rec)
        self.assertIsNone(voices.only_spoken(None, said))
        said["lines"][0]["why"] = "it could not be proven"
        less = voices.only_spoken(rec, said)
        self.assertEqual([(r["id"], r["ok"]) for r in less["lines"]], [(rows[0]["id"], False), (rows[1]["id"], True)])
        self.assertEqual((less["sound"], rows[0]["ok"]), ("/v", True))
        said["lines"][0]["why"], said["lines"][1]["why"] = "", "it could not be proven"      # a mute like the map's
        self.assertIs(voices.only_spoken(rec, said), rec)

    def test_what_the_mute_took_of_the_sentence_may_be_heard_with_it(self):
        got = spoken_words(heard="the flipping")
        got["lines"][0]["info"]["said"] = "the flipping"
        self.assertTrue(self.settled(got)[0]["ok"])

    def test_a_word_learned_beside_a_swear_word_nobody_muted_is_not_used(self):
        got = spoken_words()
        got["lines"][0]["info"]["learned"] = ["Look at that.", "Oh, shit, man!"]
        self.assertEqual([(l["ok"], l["why"]) for l in self.settled(got)],
                         [(False, voices.LEARNED_FROM_A_SWEAR_WORD), (True, "")])

    def test_a_swear_word_a_listener_only_thought_of_is_none(self):
        """What is heard beside a mute ends in the middle of a sentence, and whisper ends it: "Pull the"
        came back with the word that is muted there (Drive, 1:14:38). One word of the film whose edges
        are measured and which the mute holds explains one, in a piece that reaches up to it."""
        def ok(learned, at, *film):
            got = spoken_words()
            got["lines"][0]["info"].update(learned=learned, learned_at=at)
            words = [{"text": t, "start_cs": a * 100.0, "end_cs": b * 100.0, "placed": placed} for t, a, b, placed in film]
            hidden = voices.hidden(words, [[12, 12.5], [20, 21]], lexicon.Lexicon())
            return voices.settle(voices.word_lines([SENTENCE]), got, 48000, lexicon.Lexicon(), "PG", hidden)[0]["ok"]
        pull, at, there = ["Pull the fucking rope.", "Rope."], [[10, 11.9], [12.6, 14]], ("fuckin'", 12.1, 12.4, True)
        self.assertTrue(ok(pull, at, there))
        self.assertTrue(ok(["Pull the", "Fucking rope."], at, there))
        self.assertFalse(ok(pull, at))                                          # nobody knows of one
        self.assertFalse(ok(pull, at, ("fucking", 12.1, 12.4, False)))          # by whisper's own time
        self.assertFalse(ok(pull, at, ("fucking", 12.1, 12.7, True)))           # some of it is heard
        self.assertFalse(ok(pull, at, ("shit", 12.1, 12.4, True)))              # another word
        self.assertFalse(ok(pull, at, ("fucking", 20.2, 20.6, True)))           # another mute
        self.assertFalse(ok(pull, [[9, 11.4], [12.6, 14]], there))              # it ended long before the mute
        self.assertFalse(ok(["Fuck, pull the fucking rope.", "Rope."], at, there))   # one explains one
        self.assertFalse(ok(["Pull the fucking", "Fucking rope."], at, there))
        self.assertFalse(ok(pull, None, there))                                 # a worker that did not say where

    def test_the_lines_of_long_mutes_are_counted_by_themselves(self):
        us = [dict(u, kind=voices.LONG, captions=[]) for u in said([row(1, 0, 48, "Good."), row(2, 96, 144, "Bad.")])]
        got = answer(us)
        got["lines"][1].update(ok=False, why="it is not certain who says it")
        lines = voices.settle(us, got, 10 ** 6)
        info = voices.summary(lines)
        self.assertEqual([l["kind"] for l in lines], ["long", "long"])
        self.assertEqual((info["of"], info["words"]["of"]), (0, 0))
        self.assertEqual(info["long"], {"of": 2, "spoken": 1, "left": {"it is not certain who says it": 1}})
        self.assertIn("1 of 2 line(s) of long mutes are said again; 1 left to the background (1 it is not certain who "
                      "says it)", voices.line(info))

    def test_a_line_that_ends_at_its_seam_is_kept_too(self):
        """The film goes on with it, so it is known by where it ends and not by where it begins."""
        u, = said([row(1, 0, 48, "Good.")])
        u.update(kind=voices.LONG, captions=[], late=True)
        got = answer([u])
        got["lines"][0].update(lo=u["hi"] - 24000, hi=u["hi"])
        r, = voices.settle([u], got, 10 ** 6)
        self.assertEqual((r["ok"], r["hi"], r["late"]), (True, u["hi"], True))
        old = {"identity": "i", "lines": [r]}
        self.assertEqual(voices.keepable([u], old, "i", []), [(u, r)])
        self.assertEqual(voices.keepable([dict(u, hi=u["hi"] - 1)], old, "i", []), [])
        self.assertEqual(voices.keepable([dict(u, lo=u["hi"] - 1)], old, "i", []), [])

    def test_words_are_counted_by_themselves(self):
        got = spoken_words()
        got["lines"][1].update(ok=False, why="no words are heard in it")
        info = voices.summary(self.settled(got))
        self.assertEqual((info["of"], info["spoken"], info["left"]), (0, 0, {}))
        self.assertEqual(info["words"], {"of": 2, "spoken": 1, "left": {"no words are heard in it": 1}})

    def test_the_line_in_the_report(self):
        words = {"of": 3, "spoken": 2, "left": {"no words are heard in it": 1}}
        self.assertEqual(voices.line({"of": 0, "spoken": 0, "left": {}, "voices": 0, "words": words}),
                         "2 of 3 muted word(s) have a clean one in the same voice; 1 left to the background "
                         "(1 no words are heard in it)")
        both = voices.line({"of": 1, "spoken": 1, "left": {}, "voices": 1, "words": words})
        self.assertIn("1 of 1 line(s)", both)
        self.assertIn("2 of 3 muted word(s)", both)
        self.assertIn("no model", voices.line({"of": 0, "spoken": 0, "why": "no model", "words": dict(words, spoken=0)}))


class WorkerSeamTests(unittest.TestCase):
    """The worker as a child process: what it prints is what the engine reads."""

    def run_script(self, body):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "w.py")
        with open(path, "w") as f:
            f.write(body)
        real = voices.worker.build_voice_command
        with mock.patch.object(voices.worker, "build_voice_command",
                               side_effect=lambda a, b: real(a, b, python=sys.executable, script=path)):
            seen = []
            return voices.worker.run_voice("s.json", "o.json", on_progress=lambda *a: seen.append(a)), seen

    def test_an_answer_and_how_far_it_has_got(self):
        got, seen = self.run_script("import sys\nprint('PROGRESS 3/9', flush=True)\n"
                                    "print('VOICES ' + sys.argv[sys.argv.index('--out') + 1])\n")
        self.assertEqual((got, seen), ((True, "o.json"), [(3, 9)]))

    def test_the_reason_it_gives_is_the_reason(self):
        got, _seen = self.run_script("print('ERR no voice in it')\nraise SystemExit(1)\n")
        self.assertEqual(got, (False, "no voice in it"))


class ModelTests(unittest.TestCase):
    def test_a_folder_without_its_weights_is_not_ready_and_says_how_to_get_them(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        ok, why = voices.model_ready(d)
        self.assertFalse(ok)
        self.assertIn("fetch_voice.py", why)
        with open(os.path.join(d, "MODEL.json"), "w") as f:
            json.dump({"schema": 1, "name": "v", "revision": "r", "files": [{"name": "w.bin", "bytes": 5}]}, f)
        self.assertFalse(voices.model_ready(d)[0])
        with open(os.path.join(d, "w.bin"), "w") as f:
            f.write("12345")
        self.assertTrue(voices.model_ready(d)[0])

    def test_the_line_in_the_report(self):
        self.assertEqual(voices.line({"of": 3, "spoken": 2, "left": {"it is too long": 1}, "voices": 2}),
                         "2 of 3 line(s) behind silent black screens are said in 2 generated voice(s); "
                         "1 kept as a caption (1 it is too long)")
        self.assertIn("no model", voices.line({"of": 3, "spoken": 0, "why": "no model"}))


if __name__ == "__main__":
    unittest.main()
