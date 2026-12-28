"""The edge gate: the frame either side of every black screen is the film's own frame."""
import os
import shutil
import subprocess
import tempfile
import threading
import unittest

import edgeqc
import timing

RATE = "24000/1001"
SIZE = edgeqc.W * edgeqc.H


def _pic(level):
    return bytes(bytearray([level]) * SIZE)


def _part(level, other, share):
    """A picture at `level` whose first `share` of pixels are at `other`."""
    k = int(SIZE * share)
    return bytes(bytearray([other]) * k + bytearray([level]) * (SIZE - k))


class EdgesTests(unittest.TestCase):
    def test_the_frame_before_and_the_frame_after_every_black_range(self):
        got = edgeqc.edges([(10, 20), (40, 55)], 100)
        self.assertEqual([(e["frame"], e["side"]) for e in got],
                         [(9, "before"), (20, "after"), (39, "before"), (55, "after")])
        self.assertEqual(got[1]["span"], (10, 20))

    def test_a_range_at_either_end_of_the_film_has_one_edge(self):
        got = edgeqc.edges([(0, 5), (95, 100)], 100)
        self.assertEqual([(e["frame"], e["side"]) for e in got], [(5, "after"), (94, "before")])
        self.assertEqual(edgeqc.edges([], 100), [])
        self.assertEqual(edgeqc.edges(None, 100), [])
        self.assertEqual(edgeqc.edges([(7, 7)], 100), [])

    def test_a_film_of_unknown_length_still_has_the_frame_after(self):
        self.assertEqual([e["frame"] for e in edgeqc.edges([(10, 20)], None)], [9, 20])


class DifferenceTests(unittest.TestCase):
    def test_the_same_picture_is_zero_and_another_is_its_distance(self):
        self.assertEqual(edgeqc.difference(_pic(80), _pic(80)), 0.0)
        self.assertEqual(edgeqc.difference(_pic(80), _pic(120)), 40.0)

    def test_nothing_to_compare_is_none_not_zero(self):
        self.assertIsNone(edgeqc.difference(None, _pic(1)))
        self.assertIsNone(edgeqc.difference(_pic(1), b""))
        self.assertIsNone(edgeqc.difference(_pic(1), _pic(1)[:-1]))

    def test_a_decode_is_split_into_whole_frames(self):
        raw = _pic(1) + _pic(2) + _pic(3)[:100]
        got = edgeqc.split_frames(raw)
        self.assertEqual([f[0] for f in got], [1, 2])
        self.assertEqual(edgeqc.split_frames(b""), [])
        self.assertEqual(edgeqc.split_frames(None), [])


class JudgeTests(unittest.TestCase):
    AFTER = {"frame": 77809, "side": "after", "span": (77616, 77809)}
    BEFORE = {"frame": 77615, "side": "before", "span": (77616, 77809)}

    def test_the_films_own_frame_re_encoded_passes(self):
        row = edgeqc.judge(self.AFTER, _pic(81), {77808: _pic(30), 77809: _pic(80)}, RATE)
        self.assertEqual((row["verdict"], row["difference"], row["message"]), ("same", 1.0, ""))

    def test_the_hidden_shots_last_frame_after_the_black_screen_is_refused_and_named(self):
        """Live-caught 2026-12-28 on Drive, 53:57: every count right, every gate passed."""
        row = edgeqc.judge(self.AFTER, _pic(30),
                           {77808: _pic(30), 77809: _pic(80), 77810: _pic(80)}, RATE)
        self.assertEqual(row["verdict"], "wrong")
        self.assertEqual(row["difference"], 50.0)
        self.assertIn("the frame after the black screen at 0:54:05 (frame 77809)", row["message"])
        self.assertIn("is not the film's frame 77809", row["message"])
        self.assertIn("it is the film's frame 77808, a frame of the scene that was to be hidden",
                      row["message"])

    def test_a_hidden_frame_shown_early_is_named_too(self):
        row = edgeqc.judge(self.BEFORE, _pic(30),
                           {77614: _pic(80), 77615: _pic(80), 77616: _pic(30)}, RATE)
        self.assertEqual(row["verdict"], "wrong")
        self.assertIn("it is the film's frame 77616, a frame of the scene that was to be hidden",
                      row["message"])

    def test_a_neighbour_outside_the_scene_is_named_without_that_claim(self):
        row = edgeqc.judge(self.AFTER, _pic(30),
                           {77808: _pic(120), 77809: _pic(80), 77810: _pic(30)}, RATE)
        self.assertIn("it is the film's frame 77810", row["message"])
        self.assertNotIn("hidden", row["message"])

    def test_a_wrong_frame_that_is_no_neighbour_is_still_refused(self):
        row = edgeqc.judge(self.AFTER, _pic(200),
                           {77808: _pic(30), 77809: _pic(80), 77810: _pic(80)}, RATE)
        self.assertEqual(row["verdict"], "wrong")
        self.assertNotIn("it is the film's frame", row["message"])

    def test_a_black_screen_that_spilled_a_frame_is_refused(self):
        row = edgeqc.judge(self.AFTER, _pic(16), {77808: _pic(30), 77809: _pic(80)}, RATE)
        self.assertEqual(row["verdict"], "wrong")

    def test_a_dark_film_that_is_dark_in_both_passes(self):
        """A fade to black beside a black screen: the film itself is black there."""
        row = edgeqc.judge(self.AFTER, _pic(16), {77808: _pic(17), 77809: _pic(17)}, RATE)
        self.assertEqual(row["verdict"], "same")

    def test_a_source_that_gives_nothing_is_not_a_refusal(self):
        for src in ({}, None, {77808: _pic(30)}):
            row = edgeqc.judge(self.AFTER, _pic(80), src, RATE)
            self.assertEqual(row["verdict"], "unread", src)
            self.assertIn("could not be read from the source", row["message"])

    def test_an_edition_that_gives_no_frame_is_one(self):
        row = edgeqc.judge(self.AFTER, None, {77809: _pic(80)}, RATE)
        self.assertEqual(row["verdict"], "missing")
        self.assertIn("could not be read from the edition", row["message"])

    def test_the_line_between_the_same_and_another_picture(self):
        self.assertLess(2.0, edgeqc.REFUSE)        # a re-encode of the same frame, measured
        self.assertLess(edgeqc.REFUSE, 20.0)       # well under the fault it is for (40.8)

    def test_a_frame_that_is_its_neighbour_is_refused_inside_a_moving_shot(self):
        """MEASURED 2026-12-28 on Drive: only 2 of its 38 edges sit on a cut. At the others a
        frame from next door is the same shot a moment earlier or later, 1 to 5 apart, far
        under the line for "another picture". What gives it away is that it is much nearer
        the neighbour than the frame it should be."""
        row = edgeqc.judge(self.AFTER, _pic(78),
                           {77808: _pic(78), 77809: _pic(80), 77810: _pic(82)}, RATE)
        self.assertEqual((row["verdict"], row["difference"], row["nearest"]), ("wrong", 2.0, 0.0))
        self.assertIn("is not the film's frame 77809 (it differs by 2.0)", row["message"])
        self.assertIn("it is the film's frame 77808, a frame of the scene that was to be hidden",
                      row["message"])

    def test_the_same_shot_moving_is_not_a_slip(self):
        """The film's own frame, a code off after the re-encode, in a shot that moves: it is
        no nearer either neighbour than itself."""
        row = edgeqc.judge(self.AFTER, _pic(81),
                           {77808: _pic(78), 77809: _pic(80), 77810: _pic(82)}, RATE)
        self.assertEqual((row["verdict"], row["difference"], row["nearest"]), ("same", 1.0, 1.0))
        # Nearer a neighbour, but not by enough to say whose frame it is.
        row = edgeqc.judge(self.AFTER, _pic(79),
                           {77808: _pic(78), 77809: _pic(81), 77810: _pic(84)}, RATE)
        self.assertEqual((row["verdict"], row["difference"], row["nearest"]), ("same", 2.0, 1.0))

    def test_a_still_shot_cannot_be_told_and_is_not_refused(self):
        """Under the floor two frames are the same picture to anybody, and a ratio of two
        small numbers is the re-encode's noise."""
        row = edgeqc.judge(self.AFTER, _part(80, 81, 0.5),
                           {77808: _part(80, 81, 0.5), 77809: _pic(80)}, RATE)
        self.assertEqual((row["verdict"], row["difference"], row["nearest"]), ("same", 0.5, 0.0))

    def test_what_a_slip_takes(self):
        self.assertGreaterEqual(edgeqc.SLIP_FLOOR, 1.0)     # 3x the noise measured on Drive (0.30)
        self.assertGreaterEqual(edgeqc.SLIP_RATIO, 3.0)
        self.assertLess(edgeqc.SLIP_FLOOR, edgeqc.REFUSE)


class InsideTests(unittest.TestCase):
    """The other side of each edge: the black screen's own first and last frame."""
    AFTER = {"frame": 77809, "side": "after", "span": (77616, 77809), "inside": 77808}
    BEFORE = {"frame": 77615, "side": "before", "span": (77616, 77809), "inside": 77616}
    FILM = {77614: _pic(80), 77615: _pic(80), 77616: _pic(30)}

    def _film(self, hidden):
        """The film around the edge, with this picture as the scene's first frame."""
        film = dict(self.FILM)
        film[77616] = hidden
        return film

    def test_every_edge_names_the_black_frame_next_to_it(self):
        got = edgeqc.edges([(30, 60)], 120)
        self.assertEqual([(e["frame"], e["inside"]) for e in got], [(29, 30), (60, 59)])

    def test_a_black_frame_with_its_writing_on_it_is_black(self):
        """MEASURED 2026-12-28 on Pulp Fiction's edition, the 92 frames just inside its 46
        black screens: 97.6 to 99.5% of each is black and the rest is the writing."""
        row = edgeqc.inside(self.BEFORE, _part(0, 70, 0.024), self.FILM, RATE)
        self.assertEqual((row["verdict"], row["inside"], row["message"]), ("black", 77616, ""))
        self.assertAlmostEqual(row["black"], 0.976, places=3)

    def test_the_hidden_frame_where_the_black_screen_should_begin_is_refused_and_named(self):
        row = edgeqc.inside(self.BEFORE, _pic(31), self.FILM, RATE)
        self.assertEqual(row["verdict"], "shown")
        self.assertEqual(row["message"],
                         "the first frame of the black screen at 0:53:57 (frame 77616) is not "
                         "black: it is the film's frame 77616, a frame of the scene that was "
                         "to be hidden")

    def test_and_where_it_should_end(self):
        row = edgeqc.inside(self.AFTER, _pic(30),
                            {77808: _pic(30), 77809: _pic(80), 77810: _pic(80)}, RATE)
        self.assertEqual(row["verdict"], "shown")
        self.assertIn("the last frame of the black screen at 0:54:05 (frame 77808) is not black",
                      row["message"])
        self.assertIn("it is the film's frame 77808, a frame of the scene that was to be hidden",
                      row["message"])

    def test_the_frame_before_shown_again_is_named_without_that_claim(self):
        row = edgeqc.inside(self.BEFORE, _pic(80), self.FILM, RATE)
        self.assertEqual(row["verdict"], "shown")
        self.assertIn("it is the film's frame 77615", row["message"])
        self.assertNotIn("hidden", row["message"])

    def test_a_dark_hidden_frame_is_told_from_a_black_screen_full_of_writing(self):
        """MEASURED the same day at 30:46: the hidden frame there is 86% black, as black
        as a black screen carrying a reason, three lines of summary and two of captions.
        What tells them apart is whose picture it is."""
        dark = _part(0, 90, 0.14)
        row = edgeqc.inside(self.BEFORE, dark, self._film(dark), RATE)
        self.assertEqual(row["verdict"], "shown")
        written = _part(0, 50, 0.14)
        for film in (self.FILM, self._film(_pic(60)),
                     self._film(_pic(0)), self._film(dark)):
            row = edgeqc.inside(self.BEFORE, written, film, RATE)
            self.assertEqual(row["verdict"], "black", film[77616][:1])

    def test_another_picture_altogether_is_not_black(self):
        row = edgeqc.inside(self.BEFORE, _pic(200), self.FILM, RATE)
        self.assertEqual(row["verdict"], "shown")
        self.assertIn("is not black", row["message"])
        self.assertNotIn("it is the film's frame", row["message"])

    def test_a_film_that_is_black_there_itself_is_not_refused(self):
        """Two of Pulp Fiction's 46 black screens end on a frame the film has black."""
        film = self._film(_pic(0))
        self.assertEqual(edgeqc.inside(self.BEFORE, _part(0, 70, 0.02), film, RATE)["verdict"],
                         "black")
        # A hidden frame that is black to anybody is not a leak.
        film = self._film(_pic(3))
        self.assertEqual(edgeqc.inside(self.BEFORE, _pic(3), film, RATE)["verdict"], "black")

    def test_with_no_source_it_is_still_held_to_being_black(self):
        for src in ({}, None):
            self.assertEqual(edgeqc.inside(self.BEFORE, _pic(0), src, RATE)["verdict"], "black")
            self.assertEqual(edgeqc.inside(self.BEFORE, _pic(200), src, RATE)["verdict"],
                             "shown")

    def test_an_edition_that_gives_no_frame_is_one(self):
        row = edgeqc.inside(self.BEFORE, None, self.FILM, RATE)
        self.assertEqual(row["verdict"], "missing")
        self.assertIn("the first frame of the black screen", row["message"])
        self.assertIn("could not be read from the edition", row["message"])

    def test_what_black_takes(self):
        self.assertLess(edgeqc.BLACK, 40)           # under the dimmest writing measured (69)
        self.assertGreaterEqual(edgeqc.BLACK, 16)   # a file whose black is not at zero
        self.assertLessEqual(edgeqc.MOSTLY, 0.8)    # a black screen full of writing: 0.86


class CheckTests(unittest.TestCase):
    """The film here: frame n of the source is grey level 40 + (n // 30) * 40, so shots change
    every 30 frames; one black range, frames 30 to 59 (a whole shot)."""
    SPANS = [(30, 60)]

    @staticmethod
    def _source(n):
        return _pic(40 + (n // 30) * 40)

    def _reader(self, edition_of, source_of=None, log=None):
        source_of = source_of or self._source

        def read(path, frame, count):
            if log is not None:
                log.append((path, frame, count))
            fn = edition_of if path == "/edition.mkv" else source_of
            out = []
            for n in range(frame, frame + count):
                f = fn(n)
                if f is None:
                    break
                out.append(f)
            return out
        return read

    def _good(self, n):
        return _pic(16) if 30 <= n < 60 else self._source(n)

    def test_a_right_edition_passes_and_says_what_it_looked_at(self):
        log = []
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(self._good, log=log))
        self.assertTrue(ok)
        self.assertEqual((rep["edges"], rep["same"], rep["wrong"], rep["unread"]), (2, 2, 0, 0))
        self.assertEqual(rep["largest"], 0.0)
        self.assertEqual(rep["black"], 2)
        self.assertEqual(rep["verdict"],
                         "edge QC: 2 frame(s) beside 1 black screen(s) are the film's own, "
                         "and the black frame next to each is black")
        # The frame beside the black screen and the black one next to it from the edition,
        # and the first with its two neighbours from the source.
        self.assertEqual(log, [("/edition.mkv", 29, 2), ("/source.mkv", 28, 3),
                               ("/edition.mkv", 59, 2), ("/source.mkv", 59, 3)])
        self.assertEqual([(r["inside"], r["black"]) for r in rep["rows"]],
                         [(30, 1.0), (59, 1.0)])

    def test_a_black_screen_that_begins_a_frame_late_is_refused(self):
        """Every frame outside the black range is right, so every other check passes: the
        mask gate reads the ends of eight of a film's black screens at most."""
        def short(n):
            return _pic(16) if 31 <= n < 60 else self._source(n)
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(short))
        self.assertFalse(ok)
        self.assertEqual((rep["wrong"], rep["black"]), (1, 1))
        self.assertIn("edge QC: the first frame of the black screen", rep["error"])
        self.assertIn("(frame 30) is not black: it is the film's frame 30, a frame of the "
                      "scene that was to be hidden", rep["error"])

    def test_a_black_screen_that_ends_a_frame_early_is_refused(self):
        def short(n):
            return _pic(16) if 30 <= n < 59 else self._source(n)
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(short))
        self.assertFalse(ok)
        self.assertIn("the last frame of the black screen", rep["error"])
        self.assertIn("(frame 59) is not black", rep["error"])

    def test_a_black_screen_is_held_to_black_when_the_source_will_not_open(self):
        def short(n):
            return _pic(16) if 31 <= n < 60 else self._source(n)
        ok, rep = edgeqc.check("/edition.mkv", None, self.SPANS, RATE, 120,
                               read=self._reader(short))
        self.assertFalse(ok)
        self.assertIn("(frame 30) is not black", rep["error"])

    def test_it_says_how_far_it_is(self):
        # Live-caught 2026-12-28 on Pulp Fiction (46 black screens, 406 muted words): the
        # checking step read "0/None" for minutes. Every edge is two decodes of a 4K file.
        seen = []
        ok, _rep = edgeqc.check("/edition.mkv", "/source.mkv", [(30, 60), (90, 100)], RATE, 120,
                                read=self._reader(lambda n: _pic(16) if 30 <= n < 60
                                                  or 90 <= n < 100 else self._source(n)),
                                on_progress=lambda n, total: seen.append((n, total)))
        self.assertTrue(ok)
        self.assertEqual(seen, [(1, 4), (2, 4), (3, 4), (4, 4)])

    def test_a_picture_one_frame_late_is_refused(self):
        """The fault itself: every frame of the stretch shows the frame before it, and the
        black screen is where the plan put it. Frame 60 is then the hidden shot's last."""
        def late(n):
            return _pic(16) if 30 <= n < 60 else self._source(n - 1)
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(late))
        self.assertFalse(ok)
        self.assertEqual((rep["same"], rep["wrong"]), (1, 1))
        self.assertIn("frame 60", rep["error"])
        self.assertIn("a frame of the scene that was to be hidden", rep["error"])
        self.assertTrue(rep["error"].startswith("edge QC: "))

    def test_several_wrong_edges_are_counted(self):
        def bad(n):
            return _pic(16) if 30 <= n < 60 else _pic(250)
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(bad))
        self.assertFalse(ok)
        self.assertEqual(rep["wrong"], 2)
        self.assertIn("(and 1 more)", rep["error"])
        self.assertEqual(len(rep["failures"]), 2)

    def test_a_source_that_will_not_open_is_reported_and_refuses_nothing(self):
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(self._good, source_of=lambda n: None))
        self.assertTrue(ok)
        self.assertEqual((rep["same"], rep["unread"]), (0, 2))
        self.assertIn("could not be compared with the source", rep["verdict"])
        ok, rep = edgeqc.check("/edition.mkv", None, self.SPANS, RATE, 120,
                               read=self._reader(self._good))
        self.assertTrue(ok)
        self.assertEqual(rep["unread"], 2)

    def test_an_edition_that_will_not_give_a_frame_is_refused(self):
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(lambda n: None))
        self.assertFalse(ok)
        self.assertIn("could not be read from the edition", rep["error"])

    def test_a_film_with_no_black_screen_has_nothing_to_check(self):
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", [], RATE, 120,
                               read=self._reader(self._good))
        self.assertTrue(ok)
        self.assertEqual(rep["verdict"], "edge QC: no black screen to check")

    def test_a_stop_is_a_stop_not_a_verdict(self):
        stop = threading.Event()
        stop.set()
        ok, rep = edgeqc.check("/edition.mkv", "/source.mkv", self.SPANS, RATE, 120,
                               read=self._reader(self._good), abort=stop)
        self.assertFalse(ok)
        self.assertTrue(rep["cancelled"])


class CommandTests(unittest.TestCase):
    def test_the_read_is_counted_in_frames_and_keeps_no_clock(self):
        cmd = edgeqc.build_read_command("/ff", "/f.mkv", 12.5, 3)
        self.assertEqual(cmd[cmd.index("-ss") + 1], "12.500000")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "3")
        self.assertEqual(cmd[cmd.index("-fps_mode") + 1], "passthrough")
        self.assertEqual(cmd[cmd.index("-map") + 1], "0:v:0")
        self.assertIn("scale=160:90:flags=area,format=gray", cmd)
        self.assertEqual(cmd[-3:], ["-f", "rawvideo", "-"])

    def test_the_first_frame_is_read_with_no_seek(self):
        self.assertNotIn("-ss", edgeqc.build_read_command("/ff", "/f.mkv", None, 1))
        self.assertNotIn("-ss", edgeqc.build_read_command("/ff", "/f.mkv", 0.0, 1))


class OnRealFfmpeg(unittest.TestCase):
    """The reads on this machine's ffmpeg: a small film of four shots, an edition that is right
    and one whose picture is a frame late."""

    def setUp(self):
        import versions
        if not (versions.FFMPEG and os.path.exists(versions.FFMPEG)):
            self.skipTest("needs ffmpeg")
        self.ff = versions.FFMPEG
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def _make(self, name, luma):
        """120 frames, 24000/1001, Matroska with a sound track; `luma` is a geq expression of
        the frame number N."""
        path = os.path.join(self.d, name)
        r = subprocess.run([self.ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "color=c=gray:size=320x180:rate=24000/1001,format=gray,"
                            "geq=lum='%s'" % luma,
                            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                            "-frames:v", "120", "-shortest", "-pix_fmt", "yuv420p10le",
                            "-c:v", "ffv1", "-c:a", "pcm_s16le", path], capture_output=True)
        if r.returncode != 0:
            self.skipTest("this ffmpeg cannot write the test film")
        return path

    def test_a_right_edition_passes_and_a_late_picture_is_refused(self):
        shot = "40+40*floor(%s/30)+X/8"            # a different picture for each shot
        src = self._make("source.mkv", shot % "N")
        good = self._make("good.mkv", "if(between(N,30,59),16,%s)" % (shot % "N"))
        late = self._make("late.mkv", "if(between(N,30,59),16,%s)" % (shot % "(N-1)"))
        ok, rep = edgeqc.check(good, src, [(30, 60)], RATE, 120, ffmpeg=self.ff)
        self.assertTrue(ok, rep)
        self.assertEqual((rep["same"], rep["wrong"], rep["unread"]), (2, 0, 0))
        self.assertLess(rep["largest"], 1.0)
        ok, rep = edgeqc.check(late, src, [(30, 60)], RATE, 120, ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertEqual((rep["same"], rep["wrong"]), (1, 1))
        self.assertIn("frame 60", rep["error"])
        self.assertIn("it is the film's frame 59, a frame of the scene that was to be hidden",
                      rep["error"])

    def test_a_black_screen_a_frame_short_at_either_end_is_refused(self):
        shot = "40+40*floor(%s/30)+X/8"
        src = self._make("short-source.mkv", shot % "N")
        late = self._make("begins-late.mkv", "if(between(N,31,59),16,%s)" % (shot % "N"))
        early = self._make("ends-early.mkv", "if(between(N,30,58),16,%s)" % (shot % "N"))
        ok, rep = edgeqc.check(late, src, [(30, 60)], RATE, 120, ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertEqual(rep["wrong"], 1)
        self.assertIn("(frame 30) is not black: it is the film's frame 30, a frame of the "
                      "scene that was to be hidden", rep["error"])
        ok, rep = edgeqc.check(early, src, [(30, 60)], RATE, 120, ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertIn("(frame 59) is not black: it is the film's frame 59, a frame of the "
                      "scene that was to be hidden", rep["error"])

    def test_a_picture_one_frame_late_inside_a_slow_shot_is_refused_at_both_edges(self):
        """One shot from end to end, drifting a code and a half a frame: no cut anywhere near
        the black screen. The right edition passes; the one a frame late is refused before
        the black screen and after it."""
        drift = "40+1.5*%s+X/8"
        src = self._make("drift.mkv", drift % "N")
        good = self._make("drift-good.mkv", "if(between(N,30,59),16,%s)" % (drift % "N"))
        late = self._make("drift-late.mkv", "if(between(N,30,59),16,%s)" % (drift % "(N-1)"))
        ok, rep = edgeqc.check(good, src, [(30, 60)], RATE, 120, ffmpeg=self.ff)
        self.assertTrue(ok, rep)
        self.assertEqual(rep["same"], 2)
        ok, rep = edgeqc.check(late, src, [(30, 60)], RATE, 120, ffmpeg=self.ff)
        self.assertFalse(ok)
        self.assertEqual(rep["wrong"], 2)
        for row in rep["rows"]:
            self.assertLess(row["difference"], edgeqc.REFUSE)
            self.assertLess(row["nearest"], 0.5)
        self.assertIn("it is the film's frame 28", rep["failures"][0])
        self.assertIn("it is the film's frame 59, a frame of the scene that was to be hidden",
                      rep["failures"][1])

    def test_each_read_gives_the_frames_it_was_asked_for(self):
        """Every frame of this film is a different picture, so a read that lands a frame off,
        or hands one on twice, shows. Held against the film decoded once from its start."""
        src = self._make("count.mkv", "16+N+X/4")
        whole = subprocess.run(edgeqc.build_read_command(self.ff, src, None, 120),
                               capture_output=True).stdout
        ref = edgeqc.split_frames(whole)
        self.assertEqual(len(ref), 120)
        self.assertEqual(len(set(ref)), 120)
        wrong = []
        for n in list(range(0, 40)) + [59, 60, 61, 117, 118, 119]:
            if edgeqc._read(src, n, 3, RATE, self.ff, 60) != ref[n:n + 3]:
                wrong.append(n)
        self.assertEqual(wrong, [])
        self.assertIsNone(timing.seek_seconds(0, RATE))


if __name__ == "__main__":
    unittest.main()
