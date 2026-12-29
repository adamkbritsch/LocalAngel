"""The fill, engine side: what each part is given, the commands on real ffmpeg, and the
gate's arithmetic (decided 2026-12-27: filled in from the sound round it, never from the time of
the word)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import deps  # noqa: F401 — the engine's own site-packages, as the app runs it
import numpy as np

import channels
import muteqc
import render
import soundfill
import versions
import worker

SR = soundfill.RATE


class LayoutTests(unittest.TestCase):
    def test_a_layout_the_encoder_takes_is_kept(self):
        for layout in ("5.1", "5.1(side)", "stereo", "mono", "5.0"):
            self.assertEqual(soundfill.pcm_layout(layout, len(channels.LAYOUTS[layout])),
                             (layout, channels.LAYOUTS[layout]))

    def test_a_wider_one_is_folded_the_way_the_plain_edition_folds_it(self):
        # MEASURED 2026-12-28 on both machines' ffmpeg: a 7.1 track ships as 5.1(side).
        self.assertEqual(soundfill.pcm_layout("7.1", 8),
                         ("5.1(side)", ("FL", "FR", "FC", "LFE", "SL", "SR")))
        self.assertEqual(soundfill.pcm_layout("7.1(wide)", 8)[0], "5.1")

    def test_an_unfamiliar_spelling_goes_by_its_count_and_nothing_is_none(self):
        self.assertEqual(soundfill.pcm_layout(None, 6), ("5.1", channels.LAYOUTS["5.1"]))
        self.assertIsNone(soundfill.pcm_layout("who knows", 0))
        self.assertIsNone(soundfill.pcm_layout(None, None))

    def test_every_layout_named_is_one_the_encoder_takes(self):
        for layout in channels.LAYOUTS:
            got = soundfill.pcm_layout(layout, len(channels.LAYOUTS[layout]))
            self.assertIn(got[0], soundfill.ENCODER_LAYOUTS, layout)
            self.assertLessEqual(len(got[1]), channels.MAX_ENCODER_CHANNELS)


class SampleTests(unittest.TestCase):
    def test_seconds_become_samples_one_for_one(self):
        self.assertEqual(soundfill.sample_spans([(2.0, 3.0), (7.5031, 8.2517), (4.0, 4.0)]),
                         [(96000, 144000), (360149, 396082), (192000, 192000)])
        self.assertEqual(soundfill.sample_spans(None), [])

    def test_windows_become_whole_frames_merged(self):
        self.assertEqual(soundfill.frame_ranges([(95040, 144960), (144961, 150000), (480000, 480001)]),
                         [(396, 625), (2000, 2001)])
        self.assertEqual(soundfill.frame_ranges([(-500, 100)]), [(0, 1)])
        self.assertEqual(soundfill.frame_ranges([]), [])

    def test_a_sample_is_found_in_the_file_cut_to_those_frames(self):
        ranges = [(396, 625), (2000, 2001)]
        self.assertEqual(soundfill.offset_in(ranges, 396 * 240), 0)
        self.assertEqual(soundfill.offset_in(ranges, 396 * 240 + 7), 7)
        self.assertEqual(soundfill.offset_in(ranges, 2000 * 240 + 3), (625 - 396) * 240 + 3)
        self.assertIsNone(soundfill.offset_in(ranges, 625 * 240))
        self.assertEqual(soundfill.kept_run(ranges, 96000, 144000), (96000 - 396 * 240, 48000))
        self.assertIsNone(soundfill.kept_run(ranges, 149000, 151000))      # runs off its range

    def test_a_word_under_a_muted_scene_is_not_asked_for(self):
        """Its silence is the scene's. And for every other word the slack is what keeps a
        fill out of where a scene is listened to (the next test)."""
        scene = [(1000, 5000)]
        self.assertEqual(soundfill.askable([(100, 900), (900, 1001), (4999, 6000), (5000, 6000),
                                            (2000, 3000), (7000, 7000)], scene),
                         [True, False, False, True, False, False])
        self.assertEqual(soundfill.askable([(1, 2)], None), [True])
        spec = soundfill.worker_spec("/a.f32", ["FL"], [(100, 900), (2000, 3000)], scene, "/f", "/m")
        self.assertEqual(spec["gaps"], [[100, 900]])

    def test_the_bass_speaker_is_not_asked_whether_a_gap_is_its_fill(self):
        self.assertEqual(soundfill.wide(["FL", "FR", "FC", "LFE", "SL", "SR"]), [0, 1, 2, 4, 5])
        self.assertEqual(soundfill.wide(["FL", "FR"]), [0, 1])
        self.assertEqual(soundfill.wide(["LFE"]), [0])

    def test_the_slack_is_inside_the_guards_the_gate_listens_within(self):
        """A fill covers its mute to within SLACK of each end; the gate listens from
        START_GUARD_S in to END_GUARD_S short of the end. The first must be the smaller, or
        the gate would listen where there is no fill."""
        self.assertLess(soundfill.SLACK, muteqc.START_GUARD_S * SR)
        self.assertLess(soundfill.SLACK, muteqc.END_GUARD_S * SR)
        self.assertGreaterEqual(soundfill.SLACK, 2 * channels.GATE_FRAME_SAMPLES)


class CommandTests(unittest.TestCase):
    def test_the_decode_goes_through_the_plain_editions_own_gates(self):
        cmd = soundfill.build_decode_command("ffmpeg", "/film.mkv", 1, [(2.0, 3.0)], [(15.0, 17.0)],
                                             "5.1(side)", "/w/a.f32", "/w/t.f32", [(396, 605)])
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertTrue(graph.startswith("[0:a:1]aformat=sample_fmts=flt:channel_layouts=5.1(side),"
                                         + channels.REGROUP + ",asplit[g][t];"), graph)
        self.assertIn("[g]%s,%s[gated]" % (channels.gate([(2.0, 3.0)]), channels.gate([(15.0, 17.0)])), graph)
        self.assertIn("[t]aselect='between(n,396,604)'[taken]", graph)
        self.assertEqual(cmd[cmd.index("[gated]") + 1:cmd.index("[gated]") + 6],
                         ["-c:a", "pcm_f32le", "-f", "f32le", "/w/a.f32"])
        self.assertEqual(cmd[-1], "/w/t.f32")
        # the film's own sound is never gated on the way to the gate's copy, and never is
        # the gated branch the one that is cut
        taken = graph.split(";")[-1]
        self.assertNotIn("volume", taken)

    def test_with_no_scene_mute_there_is_one_gate(self):
        cmd = soundfill.build_decode_command("ffmpeg", "/f.mkv", 0, [(2.0, 3.0)], [], "5.1",
                                             "/a", "/t", [(1, 2)])
        self.assertEqual(cmd[cmd.index("-filter_complex") + 1].count("volume=enable"), 1)

    def test_the_encode_is_the_plain_commands(self):
        cmd = soundfill.build_encode_command("ffmpeg", "/w/a.f32", "5.1(side)", "/w/audio.eac3")
        self.assertEqual(cmd[cmd.index("-f"):cmd.index("-i") + 2],
                         ["-f", "f32le", "-ar", "48000", "-ch_layout", "5.1(side)", "-i", "/w/a.f32"])
        self.assertEqual(cmd[-5:], ["-c:a", "eac3", "-b:a", render.AUDIO_BITRATE, "/w/audio.eac3"])

    def test_hundreds_of_gaps_are_one_expression_ffmpeg_takes(self):
        ranges = [(k * 1000, k * 1000 + 300) for k in range(600)]
        cmd = soundfill.build_hear_command("ffmpeg", "/e.mkv", 0, ranges, "/h.f32")
        af = cmd[cmd.index("-af") + 1]
        self.assertEqual(af.count("between(n,"), 600)
        self.assertIn("(", af.split("aselect='")[1][:3])           # bracketed halves (ffexpr)
        self.assertIn(channels.REGROUP, af)

    def test_the_worker_is_never_told_where_the_film_is(self):
        """THE RULE, structurally: the only sound the fill worker can open is the file that
        was decoded through the mutes."""
        spec = soundfill.worker_spec("/w/audio.gated.f32", ["FL", "FR"], [(10, 20), (5, 5)],
                                     [(100, 200)], "/w/fill/fills.f32", "/m", 7)
        self.assertEqual(sorted(spec), ["channels", "cover", "fills", "gaps", "model", "muted", "pcm",
                                        "rate", "seed", "slack"])
        self.assertEqual(spec["gaps"], [[10, 20]])
        self.assertEqual(spec["slack"], soundfill.SLACK)
        self.assertEqual(worker.build_fill_command("/s.json", "/o.json", python="py", script="run_fill.py"),
                         ["py", "run_fill.py", "--spec", "/s.json", "--out", "/o.json"])
        self.assertEqual(worker.build_fill_command("/s.json", "/o.json", python="py", script="run_fill.py",
                                                   device="cpu")[-2:], ["--device", "cpu"])
        self.assertEqual(worker.parse_marker("FILLS /w/fill/said.json"), ("fills", "/w/fill/said.json"))


class RecordTests(unittest.TestCase):
    def rec(self):
        spans = [(2.0, 3.0), (7.0, 7.5), (9.0, 9.0)]
        gaps = soundfill.sample_spans(spans)
        result = {"device": "cpu", "gaps": [
            {"lo": 96000, "hi": 144000, "at": [96000, 144240], "offset": 0, "filled": True, "why": ""},
            {"lo": 336000, "hi": 360000, "at": None, "offset": None, "filled": False,
             "why": "the sound is not off where the mute was asked for"}]}
        return soundfill.record(spans, gaps, result, "5.1", ["FL", "FR", "FC", "LFE", "BL", "BR"],
                                "/w/fills.f32", "/w/taken.f32", [(396, 605)], "M@1/r1")

    def test_one_row_a_muted_word_in_the_words_own_order(self):
        rec = self.rec()
        self.assertEqual([(g["span"], g["filled"]) for g in rec["gaps"]],
                         [([2.0, 3.0], True), ([7.0, 7.5], False), ([9.0, 9.0], False)])
        self.assertEqual(rec["gaps"][2]["why"], "not asked")
        self.assertEqual(sorted(soundfill.filled(rec)), [0])
        self.assertEqual(soundfill.summary(rec),
                         (1, 3, {"the sound is not off where the mute was asked for": 1, "not asked": 1}))
        self.assertEqual((rec["rev"], rec["identity"], rec["device"]), (soundfill.FILL_REV, "M@1/r1", "cpu"))

    def test_a_row_under_a_muted_scene_says_so_whatever_the_worker_answered(self):
        spans = [(2.0, 3.0), (7.0, 7.5)]
        gaps = soundfill.sample_spans(spans)
        result = {"gaps": [{"lo": lo, "hi": hi, "at": [lo, hi], "offset": 0, "filled": True, "why": ""}
                           for lo, hi in gaps]}
        rec = soundfill.record(spans, gaps, result, "5.1", ["FL"], "/f", "/t", [], "M",
                               muted=soundfill.sample_spans([(7.2, 30.0)]))
        self.assertEqual([(g["filled"], g["why"]) for g in rec["gaps"]],
                         [(True, ""), (False, soundfill.UNDER_SCENE)])

    def test_it_is_listened_to_inside_the_same_guards_as_a_silent_mute(self):
        wins, short, uncovered = soundfill.windows(self.rec(), 0.05, 0.03, 0.04)
        self.assertEqual((short, uncovered), (0, []))
        self.assertEqual([(w["index"], w["lo"], w["hi"]) for w in wins], [(0, 98400, 142560)])

    def test_a_long_mute_is_listened_to_a_second_at_a_time_and_whole(self):
        """A marked word nobody found is muted for its slot, 6 to 59 s. Judged in one piece, 0.4 s of
        the film's own sound in it read as next to nothing and passed (2026-12-29)."""
        rec = self.rec()
        g = rec["gaps"][0]
        g["span"] = [10.0, 24.0]
        g["at"] = [480000 - 480, 24 * 48000 + 480]
        wins, _short, uncovered = soundfill.windows(rec, 0.05, 0.03, 0.04)
        mine = [w for w in wins if w["index"] == 0]
        self.assertEqual((uncovered, len(mine)), ([], 14))
        self.assertEqual((mine[0]["lo"], mine[-1]["hi"]), (482400, 24 * 48000 - 1440))
        self.assertEqual([w["hi"] for w in mine[:-1]], [w["lo"] for w in mine[1:]])
        self.assertLessEqual(max(w["hi"] - w["lo"] for w in mine), 48000)
        self.assertTrue(all((w["at"], w["offset"], w.get("scene")) == (g["at"], g["offset"], None) for w in mine))

    def test_a_fill_that_stops_short_of_what_is_listened_to_is_a_fault(self):
        rec = self.rec()
        rec["gaps"][0]["at"] = [100000, 144240]
        self.assertEqual(soundfill.windows(rec, 0.05, 0.03, 0.04)[2], [0])

    def test_a_record_from_another_revision_is_no_record(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "fill.json")
        with open(p, "w") as f:
            json.dump(self.rec(), f)
        self.assertEqual(soundfill.load(p)["layout"], "5.1")
        with open(p, "w") as f:
            json.dump(dict(self.rec(), rev=soundfill.FILL_REV + 1), f)
        self.assertIsNone(soundfill.load(p))
        self.assertIsNone(soundfill.load(os.path.join(d, "absent.json")))


def _noise(n, c, level_db, seed):
    return np.random.default_rng(seed).standard_normal((n, c)) * 10 ** (level_db / 20.0)


class VerdictTests(unittest.TestCase):
    """The numbers are the measured ones: the codec's error 41 dB under a fill (worst 29),
    the track 256 samples late."""
    N, C, REACH, LAG = 24000, 6, soundfill.LAG_REACH, 256

    def case(self, error_db=-41.0, leak_db=None, lag=None, other=None, fill_db=-45.0, word_db=-15.0):
        fill = _noise(self.N, self.C, fill_db, 1)
        taken = _noise(self.N, self.C, word_db, 2)
        inside = fill + _noise(self.N, self.C, fill_db + error_db, 3)
        if leak_db is not None:
            inside = inside + taken * 10 ** (leak_db / 20.0)
        if other is not None:
            inside = other
        heard = _noise(self.N + 2 * self.REACH, self.C, -20.0, 4)       # the film either side
        at = self.REACH + (self.LAG if lag is None else lag)
        heard[at:at + self.N] = inside
        return heard, fill, taken

    def verdict(self, heard, fill, taken, lag=256):
        return soundfill.gap_verdict(heard, fill, taken, lag)

    def test_where_the_track_sits_is_what_the_clear_gaps_agree_on(self):
        heard, fill, taken = self.case()
        lag, sure = soundfill.best_lag(heard, fill, self.REACH)
        self.assertEqual(lag, 256)
        self.assertGreater(sure, 0.99)
        # a gap that does not hold its fill agrees with it nowhere: it has no say
        lag2, unsure = soundfill.best_lag(*self.case(other=np.zeros((self.N, self.C)))[:2], self.REACH)
        self.assertLess(unsure, soundfill.SURE)
        self.assertEqual(soundfill.track_lag([(256, 0.999), (256, 0.99), (lag2, unsure), (100, 0.95)]), 256)
        self.assertIsNone(soundfill.track_lag([(lag2, unsure)]))
        self.assertIsNone(soundfill.track_lag([]))

    def test_an_honest_fill_passes_and_says_how_clear_it_is(self):
        v = self.verdict(*self.case())
        self.assertEqual(v["lag"], 256)
        self.assertAlmostEqual(v["residual_db"], -41.0, delta=1.0)
        self.assertLess(v["leak_db"], -80.0)
        self.assertEqual(soundfill.gap_ok(v, muteqc.SILENT_DB), (True, ""))

    def test_the_worst_the_codec_did_still_passes(self):
        v = self.verdict(*self.case(error_db=-28.8))
        self.assertTrue(soundfill.gap_ok(v, muteqc.SILENT_DB)[0], v)

    def test_the_word_under_the_fill_is_refused_at_a_mutes_own_limit(self):
        """A filled gap is held to the number a silent one is, for the word itself."""
        for leak_db, heard in ((-20.0, False), (-30.0, False), (-40.0, False), (-70.0, True)):
            v = self.verdict(*self.case(leak_db=leak_db))
            ok, why = soundfill.gap_ok(v, muteqc.SILENT_DB)
            self.assertEqual(ok, heard, (leak_db, v))
            if not ok:
                self.assertIn("the film's own sound", why)
        # and the reading is the word's own level in the gap: 40 dB under a word that peaks
        # near -3 dB is about -43
        v = self.verdict(*self.case(leak_db=-40.0))
        self.assertAlmostEqual(v["leak_db"], -40.0 + 20 * np.log10(np.abs(self.case()[2]).max()), delta=1.0)

    def test_a_word_back_in_the_centre_alone_is_found_under_loud_music(self):
        """Speaker by speaker: pooled over all six, music 20 dB over the voice left and
        right made a word back in the centre read 20 dB under itself."""
        heard, fill, taken = self.case()
        taken[:, 2] *= 10 ** (-20 / 20.0)                       # a voice 20 dB under the music
        at = self.REACH + self.LAG
        heard[at:at + self.N, 2] += taken[:, 2] * 10 ** (-25 / 20.0)
        v = self.verdict(heard, fill, taken)
        ok, why = soundfill.gap_ok(v, muteqc.SILENT_DB)
        self.assertFalse(ok, v)
        self.assertIn("the film's own sound", why)
        self.assertAlmostEqual(v["leak_db"], -25.0 + 20 * np.log10(np.abs(taken[:, 2]).max()), delta=1.0)

    def test_what_the_encoder_does_to_the_bass_speaker_is_not_held_against_a_fill(self):
        heard, fill, taken = self.case()
        at = self.REACH + self.LAG
        heard[at:at + self.N, 3] = 0.0                           # its fill, gone above the bass
        wide = soundfill.wide(["FL", "FR", "FC", "LFE", "SL", "SR"])
        self.assertFalse(soundfill.gap_ok(soundfill.gap_verdict(heard, fill, taken, 256), muteqc.SILENT_DB)[0])
        v = soundfill.gap_verdict(heard, fill, taken, 256, wide=wide)
        self.assertEqual(soundfill.gap_ok(v, muteqc.SILENT_DB), (True, ""))
        # but the film's own sound is looked for there too
        heard[at:at + self.N, 3] = taken[:, 3] * 0.1
        v = soundfill.gap_verdict(heard, fill, taken, 256, wide=wide)
        self.assertIn("the film's own sound", soundfill.gap_ok(v, muteqc.SILENT_DB)[1])

    def test_a_gap_that_holds_something_else_is_not_the_fill(self):
        v = self.verdict(*self.case(other=_noise(self.N, self.C, -45.0, 9)))
        ok, why = soundfill.gap_ok(v, muteqc.SILENT_DB)
        self.assertFalse(ok)
        self.assertIn("not the fill", why)

    def test_other_sound_is_never_called_the_films(self):
        """It lines up with the film's own sound a little by chance, more against a low
        rumble. Either reading refuses; the reason must be the true one."""
        rumble = _room(self.N, self.C, -10.0, 5)
        heard, fill, _taken = self.case(other=_noise(self.N, self.C, -40.0, 9))
        v = self.verdict(heard, fill, rumble)
        self.assertLess(v["of_film"], soundfill.OF_FILM / 5)
        ok, why = soundfill.gap_ok(dict(v, leak_db=-50.0), muteqc.SILENT_DB)
        self.assertEqual((ok, "not the fill" in why), (False, True))
        # and the word put back is nearly all of what is not the fill
        self.assertGreater(self.verdict(*self.case(leak_db=-40.0))["of_film"], 0.9)

    def test_a_fill_in_the_wrong_place_is_not_found(self):
        # 100 ms late: past where the gate looks, so the gap does not hold its fill
        heard, fill, taken = self.case(lag=0)
        late = np.roll(heard, 4800, axis=0)
        self.assertFalse(soundfill.gap_ok(self.verdict(late, fill, taken), muteqc.SILENT_DB)[0])

    def test_a_gap_that_is_simply_silent_passes_as_any_mute_does(self):
        v = self.verdict(*self.case(other=np.zeros((self.N, self.C))))
        self.assertLessEqual(v["peak_db"], muteqc.SILENT_DB)
        self.assertEqual(soundfill.gap_ok(v, muteqc.SILENT_DB), (True, ""))

    def test_a_film_that_is_silent_there_has_nothing_to_leak(self):
        heard, fill, _taken = self.case()
        v = self.verdict(heard, fill, np.zeros((self.N, self.C)))
        self.assertEqual(v["share"], 0.0)
        self.assertTrue(soundfill.gap_ok(v, muteqc.SILENT_DB)[0])

    def test_a_very_quiet_fill_is_held_to_the_mutes_limit_not_to_itself(self):
        # a fill at -85 dB under which the codec leaves -95: far from 20 dB clear of the
        # fill in places, and as quiet as any mute
        v = self.verdict(*self.case(fill_db=-85.0, error_db=-10.0, word_db=-15.0))
        self.assertTrue(soundfill.gap_ok(v, muteqc.SILENT_DB)[0], v)


def _room(n, c, level_db, seed):
    """Noise with a room's colour, most of it under a kilohertz, as a film's background is
    (and as the codec keeps: MEASURED, Drive's real fills come back 41 dB clear of
    themselves, white noise 3)."""
    x = np.random.default_rng(seed).standard_normal((n + 64, c))
    k = np.hanning(65)
    y = np.stack([np.convolve(x[:, i], k, mode="valid") for i in range(c)], axis=1)
    return y * 10 ** (level_db / 20.0) / np.sqrt((y ** 2).mean())


def fake_fill_worker(level_db=-40.0, fail=None, leave=(), bright=(), silent=False):
    """Stands in for worker.run_fill: fills every asked gap's silence with a room's noise,
    as the real worker's file protocol has it. `leave`: gaps it does not fill. `bright`:
    gaps it fills with loud white noise, which the codec cannot hold. `silent`: its fills
    are silence (so the track is the plain edition's)."""
    def run(spec_json, out_json, on_progress=None, abort=None, **_kw):
        if fail:
            return False, fail
        with open(spec_json) as f:
            spec = json.load(f)
        c = len(spec["channels"])
        frames = np.memmap(spec["pcm"], dtype="<f4", mode="r+").reshape(-1, c)
        gaps, written = [], 0
        with open(spec["fills"], "wb") as keep:
            for i, (lo, hi) in enumerate(sorted(tuple(g) for g in spec["gaps"])):
                quiet = ~frames[lo - spec["slack"]:hi + spec["slack"]].any(axis=1)
                idx = np.flatnonzero(quiet)
                if i in leave or not len(idx):
                    gaps.append({"lo": lo, "hi": hi, "at": None, "offset": None, "filled": False,
                                 "why": "left for the test"})
                    continue
                a, b = lo - spec["slack"] + int(idx[0]), lo - spec["slack"] + int(idx[-1]) + 1
                block = (np.zeros((b - a, c)) if silent else _noise(b - a, c, -25.0, 100 + i)
                         if i in bright else _room(b - a, c, level_db, 100 + i)).astype("<f4")
                frames[a:b] = block
                keep.write(block.tobytes())
                gaps.append({"lo": lo, "hi": hi, "at": [a, b], "offset": written, "filled": True, "why": ""})
                written += b - a
                if on_progress:
                    on_progress(i + 1, len(spec["gaps"]))
        frames.flush()
        del frames
        if spec.get("sentences"):                     # a real voice at 0.05, silent in every gap
            with open(spec["sentences"]["path"], "wb") as f:
                for lo, hi in spec["sentences"]["spans"]:
                    y = np.full(hi - lo, 0.05, dtype="<f4")
                    for a, b in spec["gaps"]:
                        y[max(0, a - lo):max(0, b - lo)] = 0.0
                    f.write(y.tobytes())
        with open(out_json, "w") as f:
            json.dump({"schema": 1, "device": "test", "gaps": gaps}, f)
        return True, out_json
    return run


class RealFfmpeg(unittest.TestCase):
    """A 7.1 track of low noise (Drive's is 7.1, and ships folded to 5.1(side)), through the
    real commands. Every track is made the way pass2 makes it: proven as it is encoded."""

    WORDS = [(2.0, 3.0), (7.5031, 8.2517), (12.0, 12.4)]
    FULL = [(15.0, 17.0)]

    def setUp(self):
        self.ff = versions.FFMPEG
        if not (self.ff and os.path.exists(self.ff)):
            self.skipTest("no ffmpeg at %s" % self.ff)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.src = os.path.join(self.d, "src.wav")
        r = subprocess.run(
            [self.ff, "-nostdin", "-v", "error", "-y",
             "-f", "lavfi", "-i", "anoisesrc=d=20:c=brown:r=48000:a=0.3:s=7",
             "-f", "lavfi", "-i", "anoisesrc=d=20:c=brown:r=48000:a=0.2:s=9",
             "-filter_complex",
             "[0:a][1:a]join=inputs=2:channel_layout=stereo[st];[st]pan=7.1|c0=c0|c1=c1|"
             "c2=0.5*c0+0.5*c1|c3=0.1*c0|c4=0.7*c1|c5=0.7*c0|c6=0.3*c0|c7=0.3*c1[a]",
             "-map", "[a]", "-c:a", "pcm_s24le", self.src], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("ffmpeg cannot build the test track: %s" % (r.stderr or "")[-200:])
        self.stream = {"sample_rate": "48000", "channel_layout": "7.1", "channels": 8}
        self._run_fill = worker.run_fill
        self.addCleanup(setattr, worker, "run_fill", self._run_fill)
        self._ready = soundfill.model_ready
        self.addCleanup(setattr, soundfill, "model_ready", self._ready)
        soundfill.model_ready = lambda model_dir=None: (True, "")
        worker.run_fill = fake_fill_worker()
        self.out = os.path.join(self.d, "audio.eac3")
        # Never the machine's own card: on the Ally a test would wait for a real session.
        self._take = soundfill.card.take
        self.addCleanup(setattr, soundfill.card, "take", self._take)
        soundfill.card.take = lambda *a, **k: (soundfill.card.Hold(), "")

    def refused_twice(self):
        """What the gate refuses is made softer once (test_covered); here that is refused too."""
        self.addCleanup(setattr, soundfill, "soften", soundfill.soften)
        soundfill.soften = lambda pcm, rec, indexes: list(indexes)

    def track(self, words=None, full=None, stream=None, src=None, prove=muteqc.fill_proof, **kw):
        return soundfill.track(src or self.src, 0, stream or self.stream,
                               self.WORDS if words is None else words,
                               self.FULL if full is None else full, self.d, self.out,
                               ffmpeg=self.ff, prove=prove, **kw)

    def plain(self, name="plain.eac3", words=None, full=None):
        out = os.path.join(self.d, name)
        r = subprocess.run(render.build_audio_command(
            self.ff, self.src, 0, self.WORDS if words is None else words, out, "24000/1001",
            layout="7.1", source_channels=8, full_mutes=self.FULL if full is None else full),
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stderr or "")[-300:])
        return out

    def test_the_decode_is_silent_exactly_where_the_plain_edition_is_and_keeps_the_rest(self):
        pcm, taken = os.path.join(self.d, "a.f32"), os.path.join(self.d, "t.f32")
        gaps = soundfill.sample_spans(self.WORDS)
        ranges = soundfill.frame_ranges([(lo - soundfill.SLACK, hi + soundfill.SLACK) for lo, hi in gaps])
        r = subprocess.run(soundfill.build_decode_command(self.ff, self.src, 0, self.WORDS, self.FULL,
                                                          "5.1(side)", pcm, taken, ranges),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stderr or "")[-300:])
        got = np.fromfile(pcm, "<f4").reshape(-1, 6)
        kept = np.fromfile(taken, "<f4").reshape(-1, 6)
        self.assertEqual(len(got), 20 * SR)
        for lo, hi in gaps + soundfill.sample_spans(self.FULL):
            self.assertFalse(got[lo + 240:hi].any(), (lo, hi))             # off, to within a frame
            self.assertTrue(got[lo - 480:lo - 240].any())
            self.assertTrue(got[hi + 240:hi + 480].any())
        # the film's own sound in the gaps, cut by the same decode: the very samples the
        # gated file has just outside each gap, so the two line up to the sample
        self.assertEqual(len(kept), sum(f1 - f0 for f0, f1 in ranges) * 240)
        for lo, hi in gaps:
            at = soundfill.offset_in(ranges, lo - 480)
            self.assertTrue(np.array_equal(kept[at:at + 240], got[lo - 480:lo - 240]))
            inside = kept[soundfill.offset_in(ranges, lo + 240):soundfill.offset_in(ranges, lo + 240) + 240]
            self.assertTrue(inside.any())                                   # and the word is in it

    def test_with_nothing_filled_the_track_is_the_plain_editions_byte_for_byte(self):
        """So a fill that fails after the decode loses nothing by having been tried, and
        the only difference a fill makes is the fill."""
        worker.run_fill = fake_fill_worker(silent=True)
        rec, why = self.track()
        self.assertIsNotNone(rec, why)
        with open(self.out, "rb") as a, open(self.plain(), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_a_filled_track_passes_the_mute_gate_and_says_so(self):
        seen = []
        rec, why = self.track(on_progress=lambda n, t: seen.append(n))
        self.assertEqual(why, "")
        self.assertEqual(soundfill.summary(rec)[:2], (3, 3))
        self.assertEqual((rec["layout"], len(rec["channels"])), ("5.1(side)", 6))
        self.assertFalse(os.path.exists(os.path.join(self.d, soundfill.PCM_NAME)))   # 8 GB a film
        self.assertEqual(soundfill.load(rec["path"])["gaps"], rec["gaps"])
        self.assertTrue(seen)
        stages = []
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec,
                               on_stage=lambda what, n: stages.append((what, n)))
        self.assertTrue(ok, rep)
        self.assertEqual(stages, [("full", 1), ("fills", 3)])               # no word is "silent"
        self.assertEqual((rep["fills"]["gaps"], rep["fills"]["lags"]), (3, [256]))
        self.assertLess(rep["fills"]["worst_residual_db"], soundfill.RESIDUAL_DB)
        self.assertLess(rep["fills"]["worst_leak_db"], muteqc.SILENT_DB - 10)
        self.assertIn("3 filled", rep["verdict"])
        # the scene's mute is still silence, and is still heard as silence
        self.assertEqual(rep["full"]["windows"], 1)
        self.assertLess(rep["full"]["peak_db"], muteqc.SILENT_DB)

    def test_a_filled_gap_is_not_silent_and_the_plain_gate_would_say_so(self):
        """The fill lane is not a way round the gate: without the record the same track is
        refused, as any track with sound in a mute is."""
        rec, _why = self.track()
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertIn("audible", rep["error"])

    def _tampered(self, rec, change):
        """The edition's track made again from the gated samples, the fills and `change`."""
        pcm, taken = os.path.join(self.d, "again.f32"), os.path.join(self.d, "again-t.f32")
        r = subprocess.run(soundfill.build_decode_command(
            self.ff, self.src, 0, self.WORDS, self.FULL, rec["layout"], pcm, taken,
            [tuple(x) for x in rec["taken_ranges"]]), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        frames = np.fromfile(pcm, "<f4").reshape(-1, 6).copy()
        fills = np.fromfile(rec["fills"], "<f4").reshape(-1, 6)
        film = np.fromfile(rec["taken"], "<f4").reshape(-1, 6)
        for g in rec["gaps"]:
            a, b = g["at"]
            frames[a:b] = fills[g["offset"]:g["offset"] + b - a]
            t = soundfill.offset_in([tuple(x) for x in rec["taken_ranges"]], a)
            change(frames, a, b, film[t:t + b - a], g)
        frames.astype("<f4").tofile(pcm)
        out = os.path.join(self.d, "tampered.eac3")
        r = subprocess.run(soundfill.build_encode_command(self.ff, pcm, rec["layout"], out),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        return out

    def test_the_word_put_back_under_one_fill_is_refused_and_says_where(self):
        rec, _why = self.track()

        def leak(frames, a, b, film, g):
            if g["span"][0] == 7.5031:
                frames[a:b] += film * 10 ** (-30 / 20.0)
        ok, rep = muteqc.check(self._tampered(rec, leak), self.WORDS, self.FULL, [],
                               ffmpeg=self.ff, fills=rec)
        self.assertFalse(ok)
        self.assertIn("0:00:07", rep["error"])
        self.assertIn("the film's own sound", rep["error"])
        self.assertEqual(rep["fills"]["bad_count"], 1)
        # and the same rebuild with nothing put back passes: the refusal is the word's
        ok, rep = muteqc.check(self._tampered(rec, lambda *a: None), self.WORDS, self.FULL, [],
                               ffmpeg=self.ff, fills=rec)
        self.assertTrue(ok, rep)

    def test_a_gap_holding_other_sound_than_its_fill_is_refused(self):
        rec, _why = self.track()

        def other(frames, a, b, film, g):
            frames[a:b] = _noise(b - a, 6, -40.0, 999)
        ok, rep = muteqc.check(self._tampered(rec, other), self.WORDS, self.FULL, [],
                               ffmpeg=self.ff, fills=rec)
        self.assertFalse(ok)
        self.assertIn("not the fill", rep["error"])

    def test_a_fill_the_codec_cannot_hold_goes_back_to_silence_and_the_rest_keep_theirs(self):
        self.refused_twice()
        """NEVER A GATE: what cannot be proven is found on the encoded track, before the
        picture is made, and costs one gap its fill. The finished film is not what fails."""
        worker.run_fill = fake_fill_worker(bright=(1,))
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual([(g["filled"], g["why"]) for g in rec["gaps"]],
                         [(True, ""), (False, soundfill.UNPROVEN), (True, "")])
        self.assertEqual(soundfill.load(rec["path"])["gaps"], rec["gaps"])   # as it ended up
        stages = []
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec,
                               on_stage=lambda what, n: stages.append((what, n)))
        self.assertTrue(ok, rep)
        self.assertEqual(stages, [("words", 1), ("full", 1), ("fills", 2)])
        self.assertLess(rep["words"]["peak_db"], muteqc.SILENT_DB)          # silence again

    def test_without_the_early_proof_the_gate_at_the_end_is_what_refuses_it(self):
        """The proof is the gate's own question asked sooner, not a way past it."""
        worker.run_fill = fake_fill_worker(bright=(1,))
        rec, _why = self.track(prove=None)
        self.assertEqual(soundfill.summary(rec)[:2], (3, 3))
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec)
        self.assertFalse(ok)
        self.assertIn("not the fill", rep["error"])
        self.assertEqual(rep["fills"]["bad_indexes"], [1])

    def test_when_nothing_can_be_proven_there_is_no_track(self):
        self.refused_twice()
        worker.run_fill = fake_fill_worker(bright=(0, 1, 2))
        rec, why = self.track()
        self.assertIsNone(rec)
        self.assertIn("no fill could be proven", why)
        self.assertFalse(os.path.exists(self.out))                          # the plain one is made

    def test_how_many_could_not_be_proven_counts_every_try(self):
        self.refused_twice()
        bad = [[0], [1, 2]] * 2                                             # asked for, then room tone alone
        rec, why = self.track(prove=lambda path, rec: ({"bad_indexes": bad.pop(0)}, None))
        self.assertIsNone(rec)
        self.assertIn("no fill could be proven once encoded (3 gap(s))", why)

    def test_a_proof_that_cannot_be_asked_is_no_track(self):
        rec, why = self.track(prove=lambda path, rec: ({}, "could not listen to the edition: x"))
        self.assertEqual((rec, why), (None, "the filled sound could not be checked: could not "
                                            "listen to the edition: x"))
        self.assertFalse(os.path.exists(self.out))

    def test_a_word_under_a_muted_scene_keeps_the_scenes_silence(self):
        words = self.WORDS + [(14.8, 15.3)]
        rec, why = self.track(words=words)
        self.assertEqual(why, "")
        self.assertEqual([(g["filled"], g["why"]) for g in rec["gaps"]][-1],
                         (False, soundfill.UNDER_SCENE))
        with open(os.path.join(self.d, "fill", "spec.json")) as f:
            self.assertEqual(len(json.load(f)["gaps"]), 3)                  # never asked for
        ok, rep = muteqc.check(self.out, words, self.FULL, [], ffmpeg=self.ff, fills=rec)
        self.assertTrue(ok, rep)

    def test_a_gap_the_worker_left_is_still_heard_as_silence(self):
        worker.run_fill = fake_fill_worker(leave=(1,))
        rec, _why = self.track()
        self.assertEqual(soundfill.summary(rec), (2, 3, {"left for the test": 1}))
        stages = []
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec,
                               on_stage=lambda what, n: stages.append((what, n)))
        self.assertTrue(ok, rep)
        self.assertEqual(stages, [("words", 1), ("full", 1), ("fills", 2)])
        self.assertLess(rep["words"]["peak_db"], muteqc.SILENT_DB)

    def test_a_record_that_is_not_this_editions_fails_the_gate(self):
        rec, _why = self.track()
        ok, rep = muteqc.check(self.out, self.WORDS[:2], self.FULL, [], ffmpeg=self.ff, fills=rec)
        self.assertFalse(ok)
        self.assertIn("not this edition's", rep["error"])
        os.unlink(rec["fills"])
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec)
        self.assertFalse(ok)

    def test_a_session_that_takes_the_card_has_the_fill_made_again_whole(self):
        """The pause ends the worker (procs.freeze) with some gaps filled and some not, and a
        gap that holds a fill is no longer the silence the worker asks for. So the track is
        decoded again and every gap filled from the start."""
        turns, whole = [], fake_fill_worker()

        def run(spec_json, out_json, **kw):
            turns.append(1)
            got = whole(spec_json, out_json, **kw)
            return (False, soundfill.procs.GAVE_WAY) if len(turns) == 1 else got
        worker.run_fill = run
        rec, why = self.track()
        self.assertEqual((why, len(turns)), ("", 2))
        self.assertEqual(soundfill.summary(rec)[:2], (3, 3))

    def test_what_was_finished_is_still_there_after_a_stop_and_gone_once_the_track_is_made(self):
        """Activated again, a film goes on inside the step it was stopped in."""
        whole, seen, ends = fake_fill_worker(), [], []

        def run(spec_json, out_json, **kw):
            with open(spec_json) as f:
                job = json.load(f)["kept"]
            seen.append((job["by"], sorted(os.listdir(job["dir"])) if os.path.isdir(job["dir"]) else None))
            os.makedirs(job["dir"], exist_ok=True)
            for name in ("a.npz", "b.npz.part"):
                with open(os.path.join(job["dir"], name), "w"):
                    pass
            self.folder = job["dir"]
            return (False, ends.pop(0)) if ends else whole(spec_json, out_json, **kw)
        worker.run_fill = run
        ends = [soundfill.procs.GAVE_WAY, soundfill.cancel.REASON]
        self.assertEqual(self.track(), (None, soundfill.cancel.REASON))
        self.assertTrue(os.path.isdir(self.folder))                      # an AI session, then Deactivate
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual([s[1] for s in seen], [None] + 2 * [["a.npz", "b.npz.part"]])
        self.assertEqual(set(s[0] for s in seen), {rec["identity"]})
        self.assertFalse(os.path.exists(self.folder))

    def test_who_may_ask_once_more_for_one_voice_keeps_what_was_finished(self):
        """One made word was heard as the one it stood for, and all the sound of the film was made anew
        for it: 213 s of an episode of 17 minutes (2026-12-29)."""
        whole = fake_fill_worker()

        def run(spec_json, out_json, **kw):
            with open(spec_json) as f:
                self.folder = json.load(f)["kept"]["dir"]
            os.makedirs(self.folder, exist_ok=True)
            with open(os.path.join(self.folder, "a.npz"), "w"):
                pass
            return whole(spec_json, out_json, **kw)
        worker.run_fill = run
        self.assertEqual(self.track(keep=True)[1], "")
        self.assertEqual(os.listdir(self.folder), ["a.npz"])
        soundfill.forget(self.folder)
        self.assertFalse(os.path.exists(self.folder))

    def test_a_track_that_is_refused_keeps_nothing(self):
        def run(spec_json, out_json, **kw):
            with open(spec_json) as f:
                job = json.load(f).get("kept")
            if job:
                os.makedirs(job["dir"], exist_ok=True)
                self.folder = job["dir"]
            return False, "no memory"
        worker.run_fill = run
        for keep in (False, True):
            self.assertIsNone(self.track(keep=keep)[0])
            self.assertFalse(os.path.exists(self.folder))

    def test_a_card_that_never_comes_free_has_the_fill_made_on_the_processor(self):
        """84 MB of model: slower, never a reason for silence. A cancel is a cancel."""
        asked, whole = [], fake_fill_worker()

        def run(spec_json, out_json, **kw):
            asked.append(kw.get("device"))
            return whole(spec_json, out_json, **kw)
        worker.run_fill = run
        soundfill.card.take = lambda *a, **k: (None, soundfill.card.BUSY)
        rec, _why = self.track()
        self.assertIsNotNone(rec)
        self.assertEqual(asked, ["cpu"])
        soundfill.card.take = lambda *a, **k: (None, soundfill.cancel.REASON)
        self.assertEqual(self.track(), (None, soundfill.cancel.REASON))
        self.assertEqual(asked, ["cpu"])

    def test_every_way_a_fill_cannot_be_made_is_a_reason_and_no_track(self):
        """Never a gate: each of these leaves the edition to the plain mutes."""
        worker.run_fill = fake_fill_worker(fail="the fill worker did not finish in 5s")
        rec, why = self.track()
        self.assertEqual((rec, why), (None, "the fill worker did not finish in 5s"))
        self.assertFalse(os.path.exists(os.path.join(self.d, soundfill.PCM_NAME)))
        self.assertFalse(os.path.exists(self.out))
        worker.run_fill = fake_fill_worker(leave=(0, 1, 2))
        rec, why = self.track()
        self.assertIsNone(rec)
        self.assertIn("no gap could be filled", why)
        worker.run_fill = fake_fill_worker()
        for stream, word in ((dict(self.stream, sample_rate="?"), "sample rate is not known"),
                             ({"sample_rate": "48000"}, "cannot be named")):
            rec, why = self.track(stream=stream)
            self.assertIsNone(rec)
            self.assertIn(word, why)
        rec, why = self.track(words=[], full=[])
        self.assertEqual((rec, why), (None, "no muted word to fill"))
        worker.run_fill = fake_fill_worker(fail="the separation model is not in /x")
        rec, why = self.track()
        self.assertEqual((rec, why), (None, "the separation model is not in /x"))
        rec, why = self.track(src=os.path.join(self.d, "absent.mkv"))
        self.assertIsNone(rec)

    def test_the_real_worker_and_model_fill_a_track_the_gate_passes(self):
        if not (os.path.exists(worker.WORKER_PY) and self._ready()[0]):
            self.skipTest("no worker venv or no separation model on this machine")
        worker.run_fill = self._run_fill
        soundfill.model_ready = self._ready
        rec, why = self.track()
        self.assertEqual(why, "")
        self.assertEqual(soundfill.summary(rec)[:2], (3, 3))
        ok, rep = muteqc.check(self.out, self.WORDS, self.FULL, [], ffmpeg=self.ff, fills=rec)
        self.assertTrue(ok, rep)
        self.assertEqual((rep["fills"]["gaps"], rep["fills"]["lags"]), (3 + 2, [256]))   # and the scene's room
        self.assertEqual(soundfill.mute_summary(rec)["silent"], 0)


class ModelTests(unittest.TestCase):
    def test_a_folder_without_its_weights_is_not_ready_and_says_how_to_get_them(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ok, why = soundfill.model_ready(d)
        self.assertFalse(ok)
        self.assertIn("fetch_separator.py", why)
        with open(os.path.join(d, "MODEL.json"), "w") as f:
            json.dump({"schema": 1, "name": "HTDemucs", "revision": "c" * 40,
                       "files": [{"name": "x.safetensors", "bytes": 4}]}, f)
        ok, why = soundfill.model_ready(d)
        self.assertFalse(ok)
        self.assertIn("x.safetensors", why)
        with open(os.path.join(d, "x.safetensors"), "wb") as f:
            f.write(b"abcd")
        self.assertEqual(soundfill.model_ready(d), (True, ""))
        self.assertEqual(soundfill.identity(d, listener=None), "HTDemucs@cccccccccccc/r%d" % soundfill.FILL_REV)


class LibraryPlaceTests(unittest.TestCase):
    def test_the_soft_sounds_are_where_a_deploy_ships_everything(self):
        """deploy/backend.sh ships worker/lib whole, and of worker's other folders only models."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(soundfill.__file__)))
        want = os.path.join("worker", "lib", "softsounds")
        self.assertTrue(soundfill.SOUNDS_DIR.endswith(want), soundfill.SOUNDS_DIR)
        self.assertTrue(os.path.isfile(os.path.join(here, want, soundfill.SOUNDS_FILE)))


if __name__ == "__main__":
    unittest.main()
