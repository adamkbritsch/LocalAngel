import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import channels
import muteqc
import render
import versions


class WindowTests(unittest.TestCase):
    def test_a_span_is_listened_to_inside_its_edges(self):
        wins, skipped = muteqc.windows([(10.0, 10.6)])
        self.assertEqual(skipped, 0)
        self.assertEqual(len(wins), 1)
        self.assertAlmostEqual(wins[0][0], 10.0 + muteqc.START_GUARD_S)
        self.assertAlmostEqual(wins[0][1], 10.6 - muteqc.END_GUARD_S)

    def test_a_span_too_short_to_listen_inside_is_counted_not_dropped_quietly(self):
        wins, skipped = muteqc.windows([(10.0, 10.05), (20.0, 21.0)])
        self.assertEqual(len(wins), 1)
        self.assertEqual(skipped, 1)

    def test_a_mute_after_the_sound_has_ended_is_not_listened_for(self):
        """Some films' sound ends before their picture (The Iron Claw, 51 s of silent credits): a
        mute there read as one the track stopped short of. Up to the end it is heard as ever."""
        wins = [(1.0, 2.0), (7.5, 9.0), (7.98, 9.0), (8.5, 9.0)]
        self.assertEqual(muteqc.before(wins, 8.0), [(1.0, 2.0), (7.5, 8.0)])
        self.assertEqual(muteqc.before(wins, None), wins)

    def test_nothing_muted_is_nothing_to_hear(self):
        self.assertEqual(muteqc.windows([]), ([], 0))
        self.assertEqual(muteqc.windows(None), ([], 0))


class CommandTests(unittest.TestCase):
    def test_only_the_muted_speakers_are_listened_to(self):
        cmd = muteqc.build_listen_command("ffmpeg", "/e.mkv", [(1.0, 2.0)], channel_indexes=[2])
        af = cmd[cmd.index("-af") + 1]
        self.assertTrue(af.startswith("pan=1c|c0=c2,"), af)
        self.assertIn("0:a:0", cmd)
        self.assertEqual(cmd[-3:], ["-f", "null", "-"])

    def test_every_speaker_when_none_is_named(self):
        cmd = muteqc.build_listen_command("ffmpeg", "/e.mkv", [(1.0, 2.0)])
        self.assertNotIn("pan=", cmd[cmd.index("-af") + 1])

    def test_two_speakers_are_both_listened_to(self):
        cmd = muteqc.build_listen_command("ffmpeg", "/e.mkv", [(1.0, 2.0)], channel_indexes=[0, 1])
        self.assertIn("pan=2c|c0=c0|c1=c1,", cmd[cmd.index("-af") + 1])

    def test_only_frames_wholly_inside_a_window_are_measured(self):
        cmd = muteqc.build_listen_command("ffmpeg", "/e.mkv", [(1.0, 2.0)])
        af = cmd[cmd.index("-af") + 1]
        self.assertIn("between(t,1.000,%.3f)" % (2.0 - muteqc.FRAME_S), af)
        self.assertLess(af.index("asetnsamples"), af.index("aselect"))

    def test_hundreds_of_windows_are_one_expression_ffmpeg_takes(self):
        import ffexpr
        wins = [(i * 3.0, i * 3.0 + 0.4) for i in range(522)]
        af = muteqc.build_listen_command("ffmpeg", "/e.mkv", wins)[-4]
        self.assertEqual(af.count("between("), 522)
        self.assertNotIn("+".join("between(t,%.3f,%.3f)" % (a, b - muteqc.FRAME_S)
                                  for a, b in wins[:ffexpr.FLAT + 1]), af)


class ParseTests(unittest.TestCase):
    TEXT = ("frame:0    pts:480480  pts_time:10.01\n"
            "lavfi.astats.Overall.Peak_level=-inf\n"
            "frame:1    pts:480960  pts_time:10.02\n"
            "lavfi.astats.Overall.Peak_level=-86.294215\n"
            "frame:2    pts:481440  pts_time:10.03\n"
            "lavfi.astats.Overall.Peak_level=-21.500000\n")

    def test_each_frame_is_a_time_and_a_peak(self):
        got = muteqc.parse_peaks(self.TEXT)
        self.assertEqual([t for t, _d in got], [10.01, 10.02, 10.03])
        self.assertEqual(got[0][1], float("-inf"))
        self.assertAlmostEqual(got[2][1], -21.5)

    def test_garbage_is_no_readings(self):
        self.assertEqual(muteqc.parse_peaks(""), [])
        self.assertEqual(muteqc.parse_peaks(None), [])
        self.assertEqual(muteqc.parse_peaks("Conversion failed!"), [])

    def test_judge_names_the_loudest_moment_per_window(self):
        v = muteqc.judge(muteqc.parse_peaks(self.TEXT), [(10.0, 10.5)])
        self.assertFalse(v["ok"])
        self.assertEqual(len(v["loud"]), 1)
        self.assertAlmostEqual(v["loud"][0]["at"], 10.03)
        self.assertAlmostEqual(v["peak_db"], -21.5)

    def test_judge_passes_silence_and_reports_the_loudest_it_heard(self):
        v = muteqc.judge([(10.01, float("-inf")), (10.02, -86.3)], [(10.0, 10.5)])
        self.assertTrue(v["ok"])
        self.assertAlmostEqual(v["peak_db"], -86.3)

    def test_a_window_nothing_was_read_in_is_a_failure_not_a_pass(self):
        """The gate that could not listen has not heard silence."""
        v = muteqc.judge([(10.01, float("-inf"))], [(10.0, 10.5), (50.0, 51.0)])
        self.assertFalse(v["ok"])
        self.assertEqual(v["unheard"], 1)


class ClockTests(unittest.TestCase):
    def test_a_time_just_short_of_a_minute_is_the_next_one(self):
        self.assertEqual([muteqc.clock(s) for s in (59.94, 59.96, 3599.97, 61.2, -1)],
                         ["0:00:59.9", "0:01:00.0", "1:00:00.0", "0:01:01.2", "0:00:00.0"])


class ReadingTests(unittest.TestCase):
    """Forty muted scenes are 233,000 readings: kept as text they were 1.2 GB in the engine, which no AI
    session can take back (2026-12-29)."""

    def listen(self, *runs):
        def run(cmd, abort=None, on_stdout=None, keep_stdout=True, **kw):
            self.assertFalse(keep_stdout)
            for text in runs:
                for line in text.splitlines():
                    on_stdout(line)
            return mock.Mock(aborted=False, returncode=0, stdout="", stderr="")
        with mock.patch.object(muteqc.procs, "run_capture", run):
            return muteqc._listen("/e.mkv", [(10.0, 10.5), (20.0, 20.5)], None, "ffmpeg", None)

    @staticmethod
    def printed(*rows):
        return "".join("frame:%d    pts:1 pts_time:%s\nlavfi.astats.Overall.Peak_level=%s\n" % (i, t, v)
                       for i, (t, v) in enumerate(rows))

    def test_what_is_printed_is_judged_line_by_line(self):
        v, err = self.listen(self.printed((10.1, "-inf"), (10.2, -80.0), (20.1, -12.5)))
        self.assertIsNone(err)
        self.assertEqual((v["ok"], v["unheard"], v["loud_count"], v["loud"][0]["at"]), (False, 0, 1, 20.1))

    def test_a_listen_begun_again_forgets_what_the_ended_one_heard(self):
        """An AI session ends it halfway and it is run again from its beginning (procs.run_capture)."""
        v, _err = self.listen(self.printed((10.1, -80.0), (20.1, -80.0)), self.printed((10.1, -80.0)))
        self.assertEqual((v["ok"], v["unheard"]), (False, 1))


class RealTrackTests(unittest.TestCase):
    """Run on a real encode: a tone in every speaker, muted by the renderer's own command."""

    def setUp(self):
        self.ff = versions.FFMPEG
        if not (self.ff and os.path.exists(self.ff)):
            self.skipTest("no ffmpeg at %s" % self.ff)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.src = os.path.join(self.d, "src.mkv")
        ins, n = [], 6
        for i in range(n):
            ins += ["-f", "lavfi", "-i", "sine=frequency=%d:sample_rate=48000:duration=30"
                    % (220 * (i + 1))]
        fc = "".join("[%d:a]" % i for i in range(n)) + \
            "amerge=inputs=%d,aformat=channel_layouts=5.1[a]" % n
        r = subprocess.run([self.ff, "-nostdin", "-v", "error", "-y"] + ins +
                           ["-filter_complex", fc, "-map", "[a]", "-c:a", "ac3", "-b:a", "640k",
                            self.src], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("ffmpeg cannot build the test track")
        self.words = [(5.0, 5.6), (12.0, 12.4)]
        self.full = [(20.0, 23.0)]

    def _edition(self, name, words, full, channel="FC"):
        out = os.path.join(self.d, name)
        cmd = render.build_audio_command(self.ff, self.src, 0, words, out, "24000/1001",
                                         layout="5.1(side)",
                                         channel_mutes={channel: list(words)} if channel else None,
                                         source_channels=6, full_mutes=full)
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, (r.stderr or "")[-300:])
        return out

    def test_it_says_what_it_is_listening_to(self):
        # Live-caught 2026-12-28 on Pulp Fiction: 406 muted words and 15 muted scenes were
        # listened to behind a page that read "0/None".
        out = self._edition("said.eac3", self.words, self.full)
        seen = []
        ok, _rep = muteqc.check(out, self.words, self.full, ["FC"], ffmpeg=self.ff,
                                on_stage=lambda what, n: seen.append((what, n)))
        self.assertTrue(ok)
        self.assertEqual(seen, [("words", 2), ("full", 1)])

    def test_an_edition_muted_as_decided_passes(self):
        out = self._edition("good.eac3", self.words, self.full)
        ok, rep = muteqc.check(out, self.words, self.full, ["FC"], ffmpeg=self.ff)
        self.assertTrue(ok, rep)
        self.assertEqual(rep["words"]["windows"], 2)
        self.assertEqual(rep["full"]["windows"], 1)
        self.assertLess(rep["words"]["peak_db"], muteqc.SILENT_DB)
        self.assertIn("silent", rep["verdict"])

    def test_an_edition_whose_mutes_never_happened_is_refused_and_says_where(self):
        out = self._edition("plain.eac3", [], [])
        ok, rep = muteqc.check(out, self.words, self.full, ["FC"], ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertIn("0:00:05", rep["error"])
        self.assertTrue(rep["words"]["loud"])

    def test_a_full_mute_that_only_took_the_dialogue_speaker_is_refused(self):
        """The music still playing under a black screen that was decided silent."""
        out = self._edition("fconly.eac3", self.words + self.full, [])
        ok, rep = muteqc.check(out, self.words, self.full, ["FC"], ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertFalse(rep["words"]["loud"])
        self.assertTrue(20.0 < rep["full"]["loud"][0]["at"] < 23.0, rep["full"]["loud"])
        self.assertIn("full mute", rep["error"])

    def test_a_word_muted_on_the_wrong_speaker_is_refused(self):
        out = self._edition("wrong.eac3", self.words, self.full, channel="FL")
        ok, rep = muteqc.check(out, self.words, self.full, ["FC"], ffmpeg=self.ff)
        self.assertFalse(ok)

    def test_nothing_muted_passes_without_listening(self):
        out = self._edition("none.eac3", [], [])
        ok, rep = muteqc.check(out, [], [], ["FC"], ffmpeg=self.ff)
        self.assertTrue(ok)
        self.assertIn("nothing", rep["verdict"])

    def test_a_file_that_cannot_be_read_is_a_failure(self):
        ok, rep = muteqc.check(os.path.join(self.d, "absent.mkv"), self.words, self.full, ["FC"],
                               ffmpeg=self.ff)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
