"""The whole-film comparison of an edition with its source (engine/editioncheck.py)."""
import array
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction

import editioncheck

RATE = Fraction(24000, 1001)
W, H = editioncheck.W, editioncheck.H


def px(v):
    return bytes(bytearray([v]) * (W * H))


class PointsTests(unittest.TestCase):
    def test_the_frames_round_every_black_range_and_through_the_film(self):
        pts = editioncheck.points([(1000, 1200)], 24000)
        for n in (952, 976, 998, 999, 1000, 1001, 1100, 1199, 1200, 1201, 1202, 1205, 1212,
                  1223, 1224, 1248):
            self.assertIn(n, pts)
        self.assertEqual(pts, sorted(set(pts)))
        spread = [n for n in pts if n < 900 or n > 1300]
        self.assertEqual(len(spread), editioncheck.SPREAD - 3)      # 150 frames apart
        self.assertLess(len(editioncheck.points([(1000, 1200)], 24000, quick=True)), len(pts))

    def test_nothing_outside_the_film(self):
        pts = editioncheck.points([(0, 10), (110, 120)], 120)
        self.assertEqual(min(pts), 0)
        self.assertEqual(max(pts), 119)
        self.assertEqual(editioncheck.points([], 0), [])

    def test_a_film_with_no_black_screen_is_still_looked_through(self):
        self.assertEqual(len(editioncheck.points([], 1600)), editioncheck.SPREAD)


class JudgeTests(unittest.TestCase):
    SPANS = [(30, 60)]

    def test_outside_a_black_range_the_frame_is_the_sources_own(self):
        self.assertEqual(editioncheck.judge(10, self.SPANS, px(90), px(90)), ("same", ""))
        self.assertEqual(editioncheck.judge(10, self.SPANS, px(90), px(91))[0], "close")
        kind, why = editioncheck.judge(60, self.SPANS, px(90), px(140))
        self.assertEqual(kind, "wrong")
        self.assertIn("differs from the source's frame by 50.0", why)
        self.assertIn("30-60", why)

    def test_inside_one_it_is_black_and_the_source_is_not_asked(self):
        self.assertEqual(editioncheck.judge(30, self.SPANS, px(16), None), ("black", ""))
        self.assertTrue(editioncheck.covered(59, self.SPANS))
        self.assertFalse(editioncheck.covered(60, self.SPANS))
        # writing on a black screen: most of it is still dark
        written = bytearray(px(16))
        written[:W * H // 10] = bytearray([200]) * (W * H // 10)
        self.assertEqual(editioncheck.judge(40, self.SPANS, bytes(written), None)[0], "black")
        kind, why = editioncheck.judge(40, self.SPANS, px(90), None)
        self.assertEqual(kind, "wrong")
        self.assertIn("inside a black range but only 0% of it is dark", why)

    def test_a_frame_that_cannot_be_read_is_not_a_pass(self):
        self.assertEqual(editioncheck.judge(10, self.SPANS, None, px(90)),
                         ("wrong", "the edition's frame could not be read"))
        self.assertEqual(editioncheck.judge(10, self.SPANS, px(90), b""),
                         ("wrong", "the source's frame could not be read"))


class SoundTests(unittest.TestCase):
    def test_the_peak_of_any_speaker(self):
        self.assertIsNone(editioncheck.peak_db(b""))
        self.assertEqual(editioncheck.peak_db(array.array("f", [0.0] * 12).tobytes()),
                         editioncheck.FLOOR_DB)
        self.assertAlmostEqual(
            editioncheck.peak_db(array.array("f", [0.0, 0.01, -0.5, 0.25]).tobytes()), -6.02, 2)

    def test_the_middle_of_a_mute_is_what_is_listened_to(self):
        self.assertEqual(editioncheck.window(10.0, 12.0), (10.12, 11.88))
        self.assertEqual(editioncheck.window(10.0, 10.2), (10.05, 10.15))
        self.assertIsNone(editioncheck.window(10.0, 10.0))

    def test_the_listen_command(self):
        cmd = editioncheck.build_listen_command("/ff", "/e.mkv", 10.12, 11.88)
        self.assertEqual(cmd[0], "/ff")
        self.assertEqual(cmd[cmd.index("-ss") + 1], "10.120")
        self.assertEqual(cmd[cmd.index("-t") + 1], "1.760")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))
        self.assertEqual(cmd[cmd.index("-map") + 1], "0:a:0")
        self.assertEqual(cmd[-3:], ["-f", "f32le", "-"])


class CheckTests(unittest.TestCase):
    """The whole check with the reads handed in: frame n of the source is the picture n."""

    def _read(self, late=0, black=(30, 60)):
        def read(path, n):
            if path == "/source.mkv":
                return px(40 + n)
            if black[0] <= n < black[1]:
                return px(16)
            return px(40 + n - late)
        return read

    def _listen(self, loud_at=None):
        def listen(path, a, b):
            return -20.0 if loud_at is not None and a <= loud_at < b else -110.0
        return listen

    def test_a_right_edition(self):
        said = []
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [(30, 60)], [(1.0, 1.4)],
                                     [(2.0, 4.0)], RATE, 120, read=self._read(),
                                     listen=self._listen(), say=said.append)
        self.assertTrue(ok, rep)
        self.assertEqual(rep["wrong"], [])
        self.assertEqual(rep["loud"], [])
        self.assertEqual(rep["black"], 30)          # every frame of so short a film is looked at
        self.assertEqual(rep["same"] + rep["close"], 90)
        self.assertEqual((rep["word_mutes"], rep["scene_mutes"]), (1, 1))
        self.assertIn("0 WRONG", rep["picture"])
        self.assertIn("1 word mute and 1 scene mute", rep["sound"])
        self.assertEqual(said[-2:], [rep["picture"], rep["sound"]])

    def test_a_box_over_a_written_word_is_part_of_the_plan(self):
        """The film's own frame is held against the edition's with the box on it: a frame without its box is wrong, and so is
        one that has a box and should not."""
        def boxed(v):
            got = bytearray(px(v))
            for y in range(editioncheck.H // 2):
                got[y * editioncheck.W:y * editioncheck.W + editioncheck.W // 2] = bytes(editioncheck.W // 2)
            return bytes(got)
        boxes, plain = dict((n, [(0, 0, 160, 90)]) for n in range(80, 90)), self._read()

        def check(painted):
            read = lambda path, n: boxed(40 + n) if path == "/edition.mkv" and n in painted else plain(path, n)
            return editioncheck.check("/source.mkv", "/edition.mkv", [(30, 60)], [], [], RATE, 120, read=read, listen=self._listen(),
                                      say=lambda s: None, boxes=boxes, size=(320, 180))
        ok, rep = check(range(80, 90))
        self.assertTrue(ok, rep["wrong"])
        ok, rep = check(range(81, 91))
        self.assertEqual((ok, [w.split(" ")[1] for w in rep["wrong"]]), (False, ["80", "90"]))

    def test_the_frames_round_a_box_are_looked_at_like_those_round_a_black_screen(self):
        asked = []

        def read(path, n):
            asked.append(n)
            return px(40)
        editioncheck.check("/source.mkv", "/edition.mkv", [], [], [], RATE, 100000, quick=True, read=read, listen=self._listen(),
                           say=lambda s: None, boxes=dict((n, [(0, 0, 2, 2)]) for n in range(5000, 5010)), size=(320, 180))
        self.assertLessEqual({4999, 5000, 5005, 5009, 5010}, set(asked))

    def test_a_picture_a_frame_late_is_named_with_its_time(self):
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [(30, 60)], [], [], RATE,
                                     120, read=self._read(late=3), listen=self._listen(),
                                     say=lambda s: None)
        self.assertFalse(ok)
        self.assertEqual(len(rep["wrong"]), 90)
        self.assertIn("frame 0 (0:00:00)", rep["wrong"][0])
        self.assertIn("differs from the source's frame by 3.0", rep["wrong"][0])

    def test_a_black_screen_that_ends_early_is_wrong(self):
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [(30, 60)], [], [], RATE,
                                     120, read=self._read(black=(30, 59)),
                                     listen=self._listen(), say=lambda s: None)
        self.assertFalse(ok)
        self.assertEqual(len(rep["wrong"]), 1)
        self.assertIn("frame 59", rep["wrong"][0])
        self.assertIn("inside a black range", rep["wrong"][0])

    def test_a_check_that_is_cut_off_has_said_what_it_found(self):
        """It takes a quarter of an hour and may be ended for a film (2026-12-29: ended past frame 360 of
        496, it had said how many it had looked at and nothing of what it saw)."""
        said, good = [], self._read(black=(30, 59))

        def read(path, n):
            if n >= 110:
                raise KeyboardInterrupt
            return good(path, n)
        with self.assertRaises(KeyboardInterrupt):
            editioncheck.check("/source.mkv", "/edition.mkv", [(30, 60)], [], [], RATE, 120, read=read,
                               listen=self._listen(), say=said.append)
        at = [i for i, s in enumerate(said) if "frame 59 (0:00:02): " in s]
        self.assertEqual(len(at), 1, said)
        counts = [i for i, s in enumerate(said) if s.startswith("  ...")]
        self.assertEqual(len(counts), 2, said)
        self.assertTrue(counts[0] < at[0] < counts[1], said)
        self.assertIn("50 of 120", said[counts[0]])
        self.assertIn("0 wrong", said[counts[0]])
        self.assertIn("100 of 120", said[counts[1]])
        self.assertIn("1 wrong", said[counts[1]])

    def test_a_mute_that_can_be_heard_is_said_at_once(self):
        said, quiet = [], self._listen(loud_at=1.2)

        def listen(path, a, b):
            if a > 60:
                raise KeyboardInterrupt
            return quiet(path, a, b)
        with self.assertRaises(KeyboardInterrupt):
            editioncheck.check("/source.mkv", "/edition.mkv", [], [(i + 1.0, i + 1.4) for i in range(70)], [],
                               RATE, 120, read=self._read(black=(0, 0)), listen=listen, say=said.append)
        self.assertEqual(sum("word mute 1.00-1.40 s: -20.0 dB" in s for s in said), 1, said)
        self.assertIn("50 of 70 mutes", said[-1])
        self.assertIn("1 too loud", said[-1])

    def test_a_film_that_is_wrong_everywhere_does_not_fill_the_log(self):
        said = []
        _ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [(30, 60)], [], [], RATE, 120,
                                      read=self._read(late=3), listen=self._listen(), say=said.append)
        self.assertEqual(len(rep["wrong"]), 90)
        self.assertEqual(sum("differs from" in s for s in said), editioncheck.NAMED)

    def test_a_mute_that_can_be_heard_is_wrong(self):
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], [(1.0, 1.4)],
                                     [(2.0, 4.0)], RATE, 120, read=self._read(black=(0, 0)),
                                     listen=self._listen(loud_at=3.0), say=lambda s: None)
        self.assertFalse(ok)
        self.assertEqual(len(rep["loud"]), 1)
        self.assertIn("scene mute 2.00-4.00 s: -20.0 dB", rep["loud"][0])
        self.assertIn("1 louder than -60 dB", rep["sound"])

    def test_a_filled_word_is_held_to_its_fill_and_not_to_silence(self):
        """Since 2026-12-28 a muted word can carry the film's own background (soundfill).
        It is not silent and is not a fault: with the film's fill record it is counted
        apart and held to the mute gate's own question of it."""
        fills = {"gaps": [{"span": [1.0, 1.4], "filled": True}, {"span": [5.0, 5.5], "filled": False}]}
        words = [(1.0, 1.4), (5.0, 5.5)]
        asked = []

        def proof(path, rec):
            asked.append(path)
            return {"gaps": 1, "bad": [], "bad_count": 0, "worst_residual_db": -41.0,
                    "worst_leak_db": -90.0}, None
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], words, [(2.0, 4.0)], RATE,
                                     120, read=self._read(black=(0, 0)),
                                     listen=self._listen(loud_at=1.2), say=lambda s: None,
                                     fills=fills, proof=proof)
        self.assertTrue(ok, rep)
        self.assertEqual(asked, ["/edition.mkv"])
        self.assertEqual((rep["word_mutes"], rep["filled"]), (1, 1))
        self.assertIn("1 filled word held to its fill", rep["sound"])
        # without the record the same edition is what it looks like: a word that can be heard
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], words, [], RATE, 120,
                                     read=self._read(black=(0, 0)),
                                     listen=self._listen(loud_at=1.2), say=lambda s: None)
        self.assertFalse(ok)

    def test_a_mute_is_longer_than_the_maps_only_for_a_word_that_is_said_in_it(self):
        """A clean word goes on to the end of one the mute cut in half (voices.widened)."""
        def of(b, *lines):
            at = [48000, int(b * 48000)]
            fills = {"rate": 48000, "gaps": [{"span": [1.0, b], "at": at, "filled": True}],
                     "lines": [{"id": "w", "lo": 48000, "hi": int(q * 48000), "why": why} for q, why in lines]}
            return editioncheck.check("/source.mkv", "/edition.mkv", [], [(1.0, 1.4)], [], RATE, 120,
                                      read=self._read(black=(0, 0)), listen=self._listen(), say=lambda s: None, fills=fills,
                                      proof=lambda p, r: ({"gaps": 1, "bad": [], "bad_count": 0, "worst_residual_db": -41.0,
                                                           "worst_leak_db": -90.0}, None))
        self.assertTrue(of(1.6, (1.6, ""))[0])
        for bad in (of(1.6), of(1.6, (1.6, "not proven")), of(1.6, (1.5, "")), of(1.8, (1.8, "")), of(1.3, (1.3, ""))):
            self.assertFalse(bad[0])
            self.assertIn("the fill record is not this edition's", bad[1]["loud"])

    def test_a_filled_word_with_the_film_in_it_is_wrong(self):
        fills = {"gaps": [{"span": [1.0, 1.4], "filled": True}]}
        bad = {"gaps": 1, "bad_count": 1, "worst_residual_db": -3.0, "worst_leak_db": -31.0,
               "bad": [{"at": 1.05, "why": "has the film's own sound in it (-31.0 dB)"}]}
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], [(1.0, 1.4)], [], RATE, 120,
                                     read=self._read(black=(0, 0)), listen=self._listen(),
                                     say=lambda s: None, fills=fills, proof=lambda p, r: (bad, None))
        self.assertFalse(ok)
        self.assertIn("filled word at 1.05 s has the film's own sound in it", rep["loud"][0])
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], [(1.0, 1.4)], [], RATE, 120,
                                     read=self._read(black=(0, 0)), listen=self._listen(),
                                     say=lambda s: None, fills=fills,
                                     proof=lambda p, r: ({}, "a fill could not be read back: x"))
        self.assertFalse(ok)
        self.assertIn("could not be read back", rep["loud"][0])

    def test_a_voice_in_a_mute_is_held_to_what_was_made_and_the_rest_is_silent(self):
        """Since 2026-12-28 a clean word can be said in a mute, with nothing else under it."""
        fills = {"rate": 48000, "scenes": [], "gaps": [{"span": [1.0, 2.0], "filled": False}],
                 "beds": [{"scene": None, "voice": "v0", "at": [48000, 72000], "filled": True}]}
        asked, heard, quiet = [], [], self._listen()
        ok, rep = editioncheck.check(
            "/source.mkv", "/edition.mkv", [], [(1.0, 2.0)], [], RATE, 120, read=self._read(black=(0, 0)),
            listen=lambda p, a, b: (heard.append((a, b)), quiet(p, a, b))[1], say=lambda s: None,
            fills=fills, proof=lambda p, r: (asked.append(p), ({}, None))[1])
        self.assertTrue(ok, rep)
        self.assertEqual((len(asked), len(heard)), (1, 1))
        self.assertGreaterEqual(heard[0][0], 1.5)

    def test_a_fill_record_for_another_edition_is_refused(self):
        fills = {"gaps": [{"span": [9.0, 9.4], "filled": True}]}
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], [(1.0, 1.4)], [], RATE, 120,
                                     read=self._read(black=(0, 0)), listen=self._listen(),
                                     say=lambda s: None, fills=fills, proof=lambda p, r: ({}, None))
        self.assertFalse(ok)
        self.assertIn("not this edition's", rep["loud"][0])

    def test_a_mute_that_could_not_be_listened_to_is_said(self):
        ok, rep = editioncheck.check("/source.mkv", "/edition.mkv", [], [(1.0, 1.4)], [], RATE,
                                     120, read=self._read(black=(0, 0)),
                                     listen=lambda p, a, b: None, say=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("1 could not be listened to", rep["sound"])


class OnRealFfmpeg(unittest.TestCase):
    """This machine's ffmpeg on a small film: an edition that is right, one whose black screen
    ends a frame early and one whose mute was never made."""

    def setUp(self):
        import versions
        if not (versions.FFMPEG and os.path.exists(versions.FFMPEG)):
            self.skipTest("needs ffmpeg")
        self.ff = versions.FFMPEG
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def _make(self, name, luma, sound="anull"):
        path = os.path.join(self.d, name)
        r = subprocess.run([self.ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "color=c=gray:size=320x180:rate=24000/1001,format=gray,"
                            "geq=lum='%s'" % luma,
                            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                            "-frames:v", "120", "-shortest", "-pix_fmt", "yuv420p10le",
                            "-af", sound, "-c:v", "ffv1", "-c:a", "pcm_s16le", path],
                           capture_output=True)
        if r.returncode != 0:
            self.skipTest("this ffmpeg cannot write the test film")
        return path

    def test_right_then_a_frame_short_then_never_muted(self):
        shot = "40+40*floor(N/30)+X/8"
        quiet = "volume=enable='between(t,2,3)':volume=0"
        src = self._make("source.mkv", shot)
        good = self._make("good.mkv", "if(between(N,30,59),16,%s)" % shot, quiet)
        short = self._make("short.mkv", "if(between(N,30,58),16,%s)" % shot, quiet)
        heard = self._make("heard.mkv", "if(between(N,30,59),16,%s)" % shot)
        args = ([(30, 60)], [], [(2.0, 3.0)], RATE, 120)
        quiet_say = lambda s: None
        ok, rep = editioncheck.check(src, good, *args, quick=True, ffmpeg=self.ff,
                                     say=quiet_say)
        self.assertTrue(ok, rep)
        self.assertEqual((len(rep["wrong"]), rep["scene_mutes"]), (0, 1))
        self.assertGreaterEqual(rep["black"], 10)
        self.assertGreaterEqual(rep["same"] + rep["close"], 30)
        # the picture alone
        ok, rep = editioncheck.check(src, short, *args, quick=True, ffmpeg=self.ff,
                                     listen=lambda p, a, b: -120.0, say=quiet_say)
        self.assertFalse(ok)
        self.assertEqual(len(rep["wrong"]), 1)
        self.assertIn("frame 59", rep["wrong"][0])
        # the sound alone
        ok, rep = editioncheck.check(src, heard, [], [], [(2.0, 3.0)], RATE, 120, quick=True,
                                     ffmpeg=self.ff, read=lambda p, n: px(50), say=quiet_say)
        self.assertFalse(ok)
        self.assertEqual((len(rep["wrong"]), len(rep["loud"])), (0, 1))


class TheBoxesTests(unittest.TestCase):
    """Every frame with a box over a written word is read once more from the finished file (boxqc.check)."""

    def main(self, verdict, moments):
        from unittest import mock
        import boxqc
        import segmap
        sm = {"media": {"rate": "24/1", "total_frames": 10, "width": 320, "height": 180}, "moments": moments}
        with mock.patch.object(segmap, "load", return_value=(sm, "loaded")), \
                mock.patch.object(editioncheck, "from_map", return_value=(([(8, 9)], [], [], "24/1", 10), "")), \
                mock.patch.object(editioncheck, "check", return_value=(True, {})) as looked, \
                mock.patch.object(editioncheck, "texts", return_value=True), \
                mock.patch.object(boxqc, "check", return_value=verdict) as asked, \
                contextlib.redirect_stdout(io.StringIO()) as said:
            code = editioncheck.main(["--map", "m", "--source", "s", "--edition", "e"])
        return code, said.getvalue(), looked.call_args[1], asked.call_args

    BOX = {"category": "seen", "decision": "box", "start_frame": 2, "end_frame": 4, "boxes": [[[0, 0, 40, 20]], [[2, 0, 42, 20]]]}

    def test_a_word_that_can_be_read_fails_the_edition(self):
        painted = {2: [(0, 0, 40, 20)], 3: [(2, 0, 42, 20)]}
        code, said, looked, asked = self.main((True, {"verdict": "box QC: fine"}), [self.BOX])
        self.assertEqual((code, looked["boxes"], looked["size"]), (0, painted, (320, 180)))
        self.assertEqual(asked[0][:4], ("e", "s", painted, [(8, 9)]))
        self.assertIn("box QC: fine", said)
        code, said, _looked, _asked = self.main((False, {"error": "box QC: frame 3"}), [self.BOX])
        self.assertEqual(code, 1)
        self.assertIn("box QC: frame 3", said)

    def test_an_edition_without_one_is_not_asked(self):
        code, said, looked, asked = self.main((False, {"error": "never asked"}), [])
        self.assertEqual((code, looked["boxes"], asked), (0, {}, None))
        self.assertNotIn("never asked", said)


class TheTextsTests(unittest.TestCase):
    """Its subtitles and chapters are asked about as well (texttracks.check), and count."""

    def main(self, wrong):
        from unittest import mock
        import segmap
        import texttracks
        sm = {"media": {"rate": "24/1", "total_frames": 10}, "moments": []}
        with mock.patch.object(segmap, "load", return_value=(sm, "loaded")), \
                mock.patch.object(editioncheck, "from_map", return_value=(([(2, 4)], [], [], "24/1", 10), "")), \
                mock.patch.object(editioncheck, "check", return_value=(True, {})), \
                mock.patch.object(texttracks, "check", return_value=(wrong, {"tracks": 1, "lines": 3, "chapters": 0})) as asked, \
                contextlib.redirect_stdout(io.StringIO()) as said:
            code = editioncheck.main(["--map", "m", "--source", "s", "--edition", "e"])
        self.assertEqual(asked.call_args[0][:4], ("e", sm, "24/1", [(2, 4)]))
        return code, said.getvalue()

    def test_a_wrong_line_fails_the_edition(self):
        self.assertEqual(self.main([])[0], 0)
        code, said = self.main(["the subtitle at 0:00:01.00 is up on a black screen"])
        self.assertEqual(code, 1)
        self.assertIn("up on a black screen", said)


if __name__ == "__main__":
    unittest.main()
