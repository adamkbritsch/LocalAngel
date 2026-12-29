"""The picture pipe: frames that stay are bit for bit, covered frames are replaced by number."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest

import deps
deps.activate()

import framepipe
import versions


def _stream(w, h, frames):
    out = b"YUV4MPEG2 W%d H%d F25:1 Ip A1:1 C420p10 XYSCSS=420P10 XCOLORRANGE=LIMITED\n" % (w, h)
    for f in frames:
        out += b"FRAME\n" + f
    return out


def _frame(w, h, seed):
    n = framepipe.frame_size(w, h)
    return bytes(bytearray((seed * 7 + i * 13) % 251 for i in range(n)))


class LevelTests(unittest.TestCase):
    def test_reference_white_in_pq_is_58_percent_not_full_scale(self):
        """Full-scale white on a PQ frame is the code for 10,000 nits. BT.2408 puts graphics at
        203."""
        self.assertAlmostEqual(framepipe.pq_signal(203.0), 0.5807, places=3)
        self.assertAlmostEqual(framepipe.pq_signal(10000.0), 1.0, places=6)
        self.assertEqual(framepipe.text_level("smpte2084"), 573)

    def test_hlg_and_everything_else(self):
        self.assertEqual(framepipe.text_level("arib-std-b67"), 721)
        self.assertEqual(framepipe.text_level("bt709"), 940)
        self.assertEqual(framepipe.text_level(None), 940)


class HeaderTests(unittest.TestCase):
    def test_reads_size_and_chroma(self):
        info = framepipe.parse_header(
            b"YUV4MPEG2 W3840 H2160 F24000:1001 Ip A1:1 C420p10 XYSCSS=420P10\n")
        self.assertEqual((info["w"], info["h"], info["chroma"]), (3840, 2160, "420p10"))

    def test_anything_else_is_refused(self):
        for bad in (b"", b"RIFF....", b"YUV4MPEG2 F25:1\n"):
            with self.assertRaises(framepipe.PipeError):
                framepipe.parse_header(bad)

    def test_frame_size_is_three_bytes_a_pixel_at_4k(self):
        self.assertEqual(framepipe.frame_size(3840, 2160), 3840 * 2160 * 3)

    def test_an_odd_dimension_rounds_its_chroma_up(self):
        self.assertEqual(framepipe.frame_size(5, 3), 2 * (15 + 2 * 3 * 2))

    def test_eight_bit_is_refused_not_guessed(self):
        with self.assertRaises(framepipe.PipeError):
            framepipe.frame_size(640, 360, "420")


class CoverRunTests(unittest.TestCase):
    def test_a_span_is_clipped_to_its_segment_and_made_relative(self):
        t = [{"id": "m1", "start_frame": 90, "end_frame": 130}]
        self.assertEqual(framepipe.cover_runs(100, 120, t), [(0, 20, ("m1",))])
        self.assertEqual(framepipe.cover_runs(120, 200, t), [(0, 10, ("m1",))])
        self.assertEqual(framepipe.cover_runs(130, 200, t), [])

    def test_the_end_frame_is_not_covered(self):
        t = [{"id": "m1", "start_frame": 10, "end_frame": 12}]
        self.assertEqual(framepipe.cover_runs(0, 50, t), [(10, 12, ("m1",))])

    def test_overlapping_filters_share_the_frames_they_both_cover(self):
        t = [{"id": "v", "start_frame": 10, "end_frame": 40},
             {"id": "n", "start_frame": 20, "end_frame": 30}]
        self.assertEqual(framepipe.cover_runs(0, 50, t),
                         [(10, 20, ("v",)), (20, 30, ("v", "n")), (30, 40, ("v",))])

    def test_touching_spans_of_one_moment_set_merge(self):
        t = [{"id": "a", "start_frame": 0, "end_frame": 10},
             {"id": "b", "start_frame": 10, "end_frame": 20}]
        self.assertEqual(framepipe.cover_runs(0, 30, t), [(0, 10, ("a",)), (10, 20, ("b",))])

    def test_nothing_covered(self):
        self.assertEqual(framepipe.cover_runs(0, 50, []), [])

    # --- notes: what is going on behind the black (describe.py, 2026-12-27) -------------------

    def test_a_note_splits_a_covered_run_and_reads_after_the_moment(self):
        t = [{"id": "m1", "start_frame": 10, "end_frame": 40}]
        n = [{"id": "d1", "start_frame": 10, "end_frame": 25},
             {"id": "d2", "start_frame": 25, "end_frame": 40}]
        self.assertEqual(framepipe.cover_runs(0, 50, t, n),
                         [(10, 25, ("m1", "d1")), (25, 40, ("m1", "d2"))])

    def test_a_note_never_covers_a_frame_by_itself(self):
        """The whole point of the separate argument: a description whose span is wrong must not
        be able to black out a second of the film."""
        t = [{"id": "m1", "start_frame": 10, "end_frame": 20}]
        n = [{"id": "d1", "start_frame": 0, "end_frame": 50}]
        self.assertEqual(framepipe.cover_runs(0, 50, t, n), [(10, 20, ("m1", "d1"))])
        self.assertEqual(framepipe.cover_runs(0, 50, [], n), [])

    def test_a_note_follows_every_moment_even_one_that_began_later(self):
        t = [{"id": "v", "start_frame": 10, "end_frame": 40},
             {"id": "n", "start_frame": 20, "end_frame": 30}]
        n = [{"id": "d1", "start_frame": 10, "end_frame": 40}]
        self.assertEqual(framepipe.cover_runs(0, 50, t, n),
                         [(10, 20, ("v", "d1")), (20, 30, ("v", "n", "d1")), (30, 40, ("v", "d1"))])

    def test_no_notes_is_exactly_the_old_answer(self):
        t = [{"id": "v", "start_frame": 10, "end_frame": 40}]
        self.assertEqual(framepipe.cover_runs(0, 50, t, None), framepipe.cover_runs(0, 50, t))
        self.assertEqual(framepipe.cover_runs(0, 50, t, []), [(10, 40, ("v",))])


class ComposeTests(unittest.TestCase):
    def test_a_plain_frame_is_limited_black_with_neutral_chroma(self):
        import numpy as np
        f = framepipe.compose(8, 4)
        self.assertEqual(len(f), framepipe.frame_size(8, 4))
        a = np.frombuffer(f, dtype="<u2")
        self.assertTrue((a[:32] == 64).all())
        self.assertTrue((a[32:] == 512).all())

    def test_a_caption_is_blended_by_its_coverage_and_leaves_chroma_alone(self):
        import numpy as np
        cover = bytes(bytearray([0, 128, 255, 255]))
        f = framepipe.compose(8, 4, [(4, 1, cover, 2, 1)], level=573)
        a = np.frombuffer(f, dtype="<u2")
        y = a[:32].reshape(4, 8)
        row = [int(v) for v in y[1]]
        self.assertEqual(row[:3] + row[4:], [64, 64, 64, 573, 573, 64, 64])
        self.assertAlmostEqual(row[3], 320, delta=1)          # half covered, half way up
        self.assertTrue((y[0] == 64).all() and (y[2:] == 64).all())
        self.assertTrue((a[32:] == 512).all())

    def test_a_line_running_off_the_frame_is_clipped(self):
        import numpy as np
        f = framepipe.compose(4, 2, [(4, 1, b"\xff" * 4, 2, 0)], level=573)
        y = np.frombuffer(f, dtype="<u2")[:8].reshape(2, 4)
        self.assertEqual(list(y[0]), [64, 64, 573, 573])
        self.assertEqual(len(framepipe.compose(4, 2, [(4, 1, b"\xff" * 4, 9, 9)])), 24)

    def test_reads_the_workers_greymap(self):
        w, h, data = framepipe.read_pgm(b"P5\n3 2\n255\n" + bytes(bytearray(range(6))))
        self.assertEqual((w, h, data), (3, 2, bytes(bytearray(range(6)))))
        with self.assertRaises(framepipe.PipeError):
            framepipe.read_pgm(b"P5\n3 2\n255\n\x00\x00")
        with self.assertRaises(framepipe.PipeError):
            framepipe.read_pgm(b"\x89PNG")


class SwitchTests(unittest.TestCase):
    W, H = 6, 4

    def _run(self, frames, runs):
        src = io.BytesIO(_stream(self.W, self.H, frames))
        dst = io.BytesIO()
        got = framepipe.switch(src, dst, (self.W, self.H), runs)
        return got, dst.getvalue()

    def test_with_nothing_covered_the_stream_is_byte_for_byte_the_same(self):
        frames = [_frame(self.W, self.H, i) for i in range(5)]
        got, out = self._run(frames, [])
        self.assertEqual(got, (5, 0))
        self.assertEqual(out, _stream(self.W, self.H, frames))

    def test_covered_frames_are_replaced_by_number_and_the_rest_untouched(self):
        frames = [_frame(self.W, self.H, i) for i in range(8)]
        black = framepipe.compose(self.W, self.H)
        got, out = self._run(frames, [(2, 4, black), (6, 7, black)])
        self.assertEqual(got, (8, 3))
        want = [frames[0], frames[1], black, black, frames[4], frames[5], black, frames[7]]
        self.assertEqual(out, _stream(self.W, self.H, want))

    def test_a_cut_short_frame_is_an_error_naming_the_frame(self):
        data = _stream(self.W, self.H, [_frame(self.W, self.H, 0)])[:-5]
        with self.assertRaises(framepipe.PipeError) as c:
            framepipe.switch(io.BytesIO(data), io.BytesIO(), (self.W, self.H), [])
        self.assertIn("frame 0", str(c.exception))

    def test_an_empty_stream_says_the_decoder_produced_nothing(self):
        with self.assertRaises(framepipe.PipeError) as c:
            framepipe.switch(io.BytesIO(b""), io.BytesIO(), (self.W, self.H), [])
        self.assertIn("no picture", str(c.exception))

    def test_the_wrong_size_is_refused_before_anything_is_written(self):
        dst = io.BytesIO()
        with self.assertRaises(framepipe.PipeError):
            framepipe.switch(io.BytesIO(_stream(8, 4, [])), dst, (self.W, self.H), [])
        self.assertEqual(dst.getvalue(), b"")

    def test_a_replacement_of_the_wrong_size_is_refused(self):
        with self.assertRaises(framepipe.PipeError):
            self._run([_frame(self.W, self.H, 0)], [(0, 1, b"\x00" * 10)])

    def test_a_replacement_is_made_when_its_turn_comes_and_let_go_after_it(self):
        """A stretch of a 4K film has thirty of them, 25 MB each, and nothing can take the engine's own
        memory back while an AI session needs it (2026-12-29)."""
        frames, there, most = [_frame(self.W, self.H, i) for i in range(8)], [], []

        class Frame(bytes):
            def __del__(self):
                there.pop()

        def make():
            there.append(1)
            most.append(len(there))
            return Frame(framepipe.compose(self.W, self.H))
        runs = [(i, i + 2, make) for i in (0, 2, 5)]
        got, out = self._run(frames, runs)
        self.assertEqual(got, (8, 6))
        self.assertEqual(most, [1, 1, 1])
        black = framepipe.compose(self.W, self.H)
        self.assertEqual(out, _stream(self.W, self.H, [black] * 4 + [frames[4]] + [black] * 2 + [frames[7]]))

    def test_one_made_late_of_the_wrong_size_is_refused_too(self):
        with self.assertRaises(framepipe.PipeError):
            self._run([_frame(self.W, self.H, 0)], [(0, 1, lambda: b"\x00" * 10)])

    def test_a_pipe_that_returns_short_reads_still_yields_whole_frames(self):
        class Dribble(io.BytesIO):
            def readinto(self, b):
                return io.BytesIO.readinto(self, memoryview(b)[:7])
        frames = [_frame(self.W, self.H, i) for i in range(3)]
        dst = io.BytesIO()
        got = framepipe.switch(Dribble(_stream(self.W, self.H, frames)), dst,
                               (self.W, self.H), [])
        self.assertEqual(got, (3, 0))
        self.assertEqual(dst.getvalue(), _stream(self.W, self.H, frames))


class BoxTests(unittest.TestCase):
    """A box over a word that is seen: painted into a frame that stays, by its number."""
    W, H = 64, 48

    def _planes(self, data):
        import numpy as np
        a = np.frombuffer(data, "<u2")
        n, c = self.W * self.H, (self.W // 2) * (self.H // 2)
        return (a[:n].reshape(self.H, self.W), a[n:n + c].reshape(self.H // 2, self.W // 2),
                a[n + c:].reshape(self.H // 2, self.W // 2))

    def _run(self, frames, boxes, runs=()):
        dst = io.BytesIO()
        self.assertEqual(framepipe.switch(io.BytesIO(_stream(self.W, self.H, frames)), dst, (self.W, self.H), runs,
                                          boxes=boxes), (len(frames), sum(hi - lo for lo, hi, _f in runs)))
        out, size = dst.getvalue(), framepipe.frame_size(self.W, self.H)
        head = out.index(b"\n") + 1
        self.assertEqual(len(out) - head, len(frames) * (size + 6))
        return [out[head + i * (size + 6) + 6:head + (i + 1) * (size + 6)] for i in range(len(frames))]

    def _expect(self, frame, x0, y0, x1, y1):
        """`frame` with exactly these luma pixels black, and the colour under them grey."""
        y, u, v = (p.copy() for p in self._planes(frame))
        y[y0:y1, x0:x1] = 64
        for c in (u, v):
            c[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = 512
        return y.tobytes() + u.tobytes() + v.tobytes()

    def test_it_is_black_and_everything_else_is_untouched(self):
        frames = [_frame(self.W, self.H, i) for i in range(4)]
        got = self._run(frames, {1: [(10, 8, 30, 20)], 3: [(0, 0, 4, 4), (60, 44, 64, 48)]})
        self.assertEqual([got[0], got[2]], [frames[0], frames[2]])
        self.assertEqual(got[1], self._expect(frames[1], 10, 8, 30, 20))
        self.assertEqual(got[3], self._expect(self._expect(frames[3], 0, 0, 4, 4), 60, 44, 64, 48))

    def test_every_pixel_it_touches_is_black_and_the_colour_is_never_cut_in_half(self):
        frames = [_frame(self.W, self.H, 5)]
        self.assertEqual(self._run(frames, {0: [(11.4, 7.9, 29.1, 19.2)]})[0], self._expect(frames[0], 10, 6, 30, 20))

    def test_one_that_reaches_out_of_the_picture_ends_at_its_edge(self):
        frames = [_frame(self.W, self.H, 5)] * 2
        got = self._run(frames, {0: [(-20, 30, 12, 90)], 1: [(70, 10, 90, 20)]})
        self.assertEqual(got, [self._expect(frames[0], 0, 30, 12, 48), frames[1]])

    def test_a_black_screen_over_it_is_the_black_screen(self):
        frames = [_frame(self.W, self.H, i) for i in range(3)]
        black = framepipe.compose(self.W, self.H)
        got = self._run(frames, {0: [(10, 8, 30, 20)], 1: [(10, 8, 30, 20)]}, [(1, 2, black)])
        self.assertEqual(got, [self._expect(frames[0], 10, 8, 30, 20), black, frames[2]])


class RateTests(unittest.TestCase):
    def test_the_encoder_is_told_the_rate_the_film_is_worked_at(self):
        """The decoder names the rate the container declares, right or wrong, and x265 writes it
        into the picture stream and shares out its bits by it."""
        stream = b"YUV4MPEG2 W320 H180 F500:21 Ip A1:1 C420p10\nFRAME\n" + bytes(framepipe.frame_size(320, 180))
        dst = io.BytesIO()
        self.assertEqual(framepipe.switch(io.BytesIO(stream), dst, (320, 180), [], rate="24000/1001"), (1, 0))
        self.assertEqual(dst.getvalue(), stream.replace(b"F500:21", b"F24000:1001"))


class RealDecoderTests(unittest.TestCase):
    """The claim the module is built on, on this machine's ffmpeg."""

    def setUp(self):
        self.ff = versions.FFMPEG
        if not (self.ff and os.path.exists(self.ff)):
            self.skipTest("needs ffmpeg")
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def _decode(self, extra):
        import render
        src = os.path.join(self.d, "s.mkv")
        if not os.path.exists(src):
            r = subprocess.run([self.ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                                "testsrc2=size=320x180:rate=25,format=yuv420p10le",
                                "-frames:v", "12", "-c:v", "ffv1", src], capture_output=True)
            if r.returncode != 0:
                self.skipTest("this ffmpeg cannot write the lossless test source")
        cmd = render.build_seg_decode_command(self.ff, src, None, 12)
        if extra:
            i = cmd.index("-pix_fmt")
            cmd = cmd[:i] + extra + cmd[i:]
        return subprocess.run(cmd, capture_output=True).stdout

    def test_the_decode_reaches_the_encoder_bit_for_bit_and_the_cover_is_exact(self):
        import numpy as np
        raw = self._decode([])
        black = framepipe.compose(320, 180)
        dst = io.BytesIO()
        got = framepipe.switch(io.BytesIO(raw), dst, (320, 180), [(4, 7, black)])
        self.assertEqual(got, (12, 3))
        out = dst.getvalue()
        n = framepipe.frame_size(320, 180)
        head = raw.index(b"\n") + 1
        step = len(b"FRAME\n") + n
        for i in range(12):
            a = raw[head + i * step:head + (i + 1) * step]
            b = out[head + i * step:head + (i + 1) * step]
            if 4 <= i < 7:
                y = np.frombuffer(b[6:6 + 320 * 180 * 2], dtype="<u2")
                self.assertTrue((y == 64).all(), "frame %d is not black" % i)
            else:
                self.assertEqual(a, b, "frame %d was touched" % i)

    def test_why_the_box_filter_is_gone(self):
        """drawbox takes 8-bit video only, and ffmpeg converts around it without a word: the
        frames it does NOT cover lose two bits. If a build ever learns 10-bit this fails, and
        the comment at the top of framepipe.py wants updating — the frame swap does not."""
        import numpy as np
        plain = self._decode([])
        boxed = self._decode(["-vf", "drawbox=x=0:y=0:w=1:h=1:color=black@0:t=fill"])
        if not boxed:
            self.skipTest("this ffmpeg has no drawbox")
        n = framepipe.frame_size(320, 180)
        head = plain.index(b"\n") + 1 + 6
        y0 = np.frombuffer(plain[head:head + 320 * 180 * 2], dtype="<u2")
        y1 = np.frombuffer(boxed[boxed.index(b"\n") + 7:][:320 * 180 * 2], dtype="<u2")
        self.assertLess(float((y0 % 4 == 0).mean()), 0.9)
        self.assertEqual(float((y1 % 4 == 0).mean()), 1.0)


if __name__ == "__main__":
    unittest.main()
