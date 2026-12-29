"""The sound and the picture on one clock, the picture's (render.on_picture_clock).

MEASURED 2026-12-28 on the headers of 790 of Adam's films: 110 were refused because their sound
does not start at 0 (Requiem for a Dream 2.9 s, Live and Let Die 3.8 s), and 214 end their sound
more than 50 ms before or after the picture and were refused AFTER the whole encode (The Iron
Claw 51 s before it, Don't Look Up 294 s after). 36 have a picture that starts after 0, two of
them by 1.9 s: those were made, with the sound that far off the picture and nothing to say so.

Every film here has a click at a known moment OF THE PICTURE and is put through the real thing."""

import array
import os
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

import editioncheck
import frames
import maskqc
import pass1
import pass2
import probe
import render
import segmap
import settings
import shots
import soundfill
import subtitles
import timing
import versions
import voices

W, H, RATE = 320, 180, "24000/1001"
SECONDS = 10.01                       # 240 frames
HEARD, SWORN = 7.0, 4.0               # a click that stays, and one inside the muted word
SR = 48000


def have(*tools):
    return all(shutil.which(t) or os.path.exists(t) for t in tools)


def ffmpeg(*args):
    subprocess.run([versions.FFMPEG, "-v", "error", "-y"] + [str(a) for a in args], check=True)


def samples(path, *before):
    raw = subprocess.run([versions.FFMPEG, "-v", "error"] + list(before) +
                         ["-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, check=True).stdout
    out = array.array("h")
    out.frombytes(raw[:len(raw) // 2 * 2])
    return out


def clicks(sound):
    """Where the clicks start, in seconds, to the millisecond or so."""
    out, last = [], -SR
    for i, v in enumerate(sound):
        if abs(v) > 8000:
            if i - last > SR // 4:
                out.append(i / float(SR))
            last = i
    return out


class ChainTests(unittest.TestCase):
    def test_the_sound_begins_and_ends_with_the_picture(self):
        self.assertEqual(render.on_picture_clock("0.000000", 10.01),
                         "aresample=async=1:first_pts=0,atrim=end=10.010000")
        self.assertEqual(render.on_picture_clock("1.900000"),
                         "asetpts=PTS-round(1.900000/TB),aresample=async=1:first_pts=0")

    def test_a_start_nobody_wrote_down_is_nothing(self):
        for start in (None, "N/A", "", "x"):
            self.assertEqual(render.on_picture_clock(start), "aresample=async=1:first_pts=0")
        self.assertEqual(probe.start_of({"start_time": "0.084000"}), Fraction(84, 1000))
        self.assertEqual(probe.start_of({}), 0)

    def test_the_timestamps_are_the_files_own(self):
        """ffmpeg counts from the earliest stream it READS unless it is told not to, and reading
        the sound alone that is the sound: a start could never be seen."""
        cmd = render.build_audio_command("ffmpeg", "f.mkv", 0, [], "o.eac3", RATE, clock="C")
        self.assertLess(cmd.index("-copyts"), cmd.index("-i"))
        self.assertEqual(cmd[cmd.index("-af") + 1], "C")
        self.assertNotIn("-copyts", render.build_audio_command("ffmpeg", "f", 0, [], "o", RATE))


    def test_the_fill_and_the_voices_hear_the_track_on_it_too(self):
        """They are given the track's own description, and the clock rides on it (pass2)."""
        fill = soundfill.build_decode_command("ffmpeg", "f.mkv", 0, [(1.0, 2.0)], [], "5.1", "p", "t",
                                              [(0, 9)], clock="C")
        said = voices.build_decode_command("ffmpeg", "f.mkv", 0, "5.1", 6, [(1.0, 2.0)], "o", clock="C")
        for cmd in (fill, said):
            self.assertLess(cmd.index("-copyts"), cmd.index("-i"))
        self.assertTrue(fill[fill.index("-filter_complex") + 1].startswith("[0:a:0]C,aformat="))
        self.assertTrue(said[said.index("-af") + 1].startswith("C,"))
        for module in (soundfill, voices):
            self.assertIn('clock=(stream or {}).get("clock")', open(module.__file__).read())


class SeekTests(unittest.TestCase):
    def test_a_seek_counts_from_the_file_and_a_frame_from_the_picture(self):
        late = Fraction(19, 10)
        for f in (timing.seek_seconds, timing.copy_seek_seconds):
            self.assertAlmostEqual(f(48, RATE, late=late) - f(48, RATE), 1.9, places=9)
        self.assertIsNone(timing.seek_seconds(0, RATE, late=late))   # no seek: the first picture there is

    def test_how_late_a_picture_is(self):
        def of(picture, begins):
            return probe.picture_late({"streams": [{"codec_type": "audio", "start_time": begins},
                                                   {"codec_type": "video", "start_time": picture}],
                                       "format": {"start_time": begins}})
        self.assertEqual(of("1.900000", "0.000000"), Fraction(19, 10))
        self.assertEqual(of("0.084000", "0.084000"), 0)
        self.assertEqual(of("0.000000", "-0.044000"), Fraction(44, 1000))
        self.assertEqual(of("N/A", None), 0)
        self.assertEqual(probe.picture_late({}), 0)
        self.assertEqual(probe.picture_late(None), 0)


class LengthTests(unittest.TestCase):
    """A track may end before the picture only where the film's own does."""

    def test_the_picture_s_length_is_right_and_the_film_is_not_asked(self):
        for got in (10.0, 10.04, 9.97):
            self.assertEqual(render.sound_length_verdict(got, 10.0)[0], True)

    def test_a_short_track_is_right_only_against_a_film_as_short(self):
        self.assertTrue(render.sound_length_verdict(7.02, 10.0, 7.0)[0])
        for film in (None, 10.0, 8.0, 12.0):
            ok, why, _want = render.sound_length_verdict(7.02, 10.0, film)
            self.assertFalse(ok)
            self.assertIn("7.020", why)

    def test_a_track_past_the_picture_is_never_right(self):
        ok, why, _want = render.sound_length_verdict(12.0, 10.0, 12.0)
        self.assertFalse(ok)
        self.assertIn("past the end", why)


@unittest.skipUnless(have(versions.FFMPEG, versions.FFPROBE, versions.X265, versions.MKVMERGE),
                     "needs the real tools")
class ClockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.made = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.made, True)
        cls.picture = os.path.join(cls.made, "v.mkv")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=10" % (W, H, RATE), "-c:v", "libx264",
               "-preset", "ultrafast", "-bf", "2", "-pix_fmt", "yuv420p", cls.picture)
        cls.copied = os.path.join(cls.made, "h.mkv")           # the only kind copied in stretches
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=10" % (W, H, RATE), "-c:v", "libx265",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params",
               "log-level=error:keyint=24:min-keyint=24:scenecut=0:open-gop=0:bframes=3", cls.copied)

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(setattr, settings, "STATE_DIR", settings.STATE_DIR)
        settings.STATE_DIR = os.path.join(self.d, "state")

    def film(self, picture=0.0, sound=0.0, until=SECONDS, codec=("flac",), ext="mkv", bsf=None,
             of=None, picture_codec=("copy",)):
        """A film whose picture and sound start at those container times, the sound ending at
        `until` on the picture's clock."""
        wav, path = os.path.join(self.d, "a.wav"), os.path.join(self.d, "Film (2020)." + ext)
        at = [picture + t - sound for t in (SWORN, HEARD)]
        ffmpeg("-f", "lavfi", "-i", "aevalsrc='if(%s,0.8,0)+0.01*sin(2*PI*300*t)':s=%d:d=%f" % (
            "+".join("between(t,%f,%f)" % (t, t + 0.05) for t in at), SR, picture + until - sound),
            wav)
        ffmpeg(*(["-itsoffset", picture, "-i", of or self.picture, "-itsoffset", sound, "-i", wav,
                  "-map", "0:v", "-map", "1:a", "-c:v"] + list(picture_codec) + ["-c:a"] + list(codec)
                 + (["-bsf:a", bsf] if bsf else [])
                 + ["-metadata:s:a:0", "language=eng", "-avoid_negative_ts", "disabled", path]))
        return path

    def render(self, src, tail_mute=False, black=None, seg_seconds=300, **patched):
        vs = probe.video_stream(probe.probe(src))
        n = probe.packet_frame_count(src)
        sm = segmap.new_map(probe.fingerprint(src), os.path.basename(src), n * 1001 / 24000.0,
                            RATE, W, H)
        sm["media"].update(total_frames=n, active_area=[W, H, 0, 0], time_base=vs["time_base"])
        sm.update(tier="PG", state="approved", cuts=[])
        spans = [(SWORN - .1, SWORN + .2)] + ([(8.5, 9.2)] if tail_mute else [])
        sm["moments"] = [
            {"bucket": "review", "coarse_boxes": [], "confidence": .93, "note": "", "shot_id": None,
             "sources": ["asr"], "tracks": None, "id": "m%04d" % i, "category": "language",
             "label": "profanity", "severity": 4, "decision": "mute", "text": "damn",
             "start_frame": int(a * 24000 / 1001), "end_frame": int(b * 24000 / 1001) + 1,
             "peak_frame": int(a * 24000 / 1001)} for i, (a, b) in enumerate(spans)]
        if black:
            sm["moments"].append(dict(sm["moments"][0], id="m0099", category="violence", label="violence",
                                      decision="blackout", text="", start_frame=black[0],
                                      end_frame=black[1], peak_frame=black[0]))
        path = os.path.join(self.d, "map.json")
        segmap.save(sm, path, "2026-12-28T00:00:00Z")
        with mock.patch.multiple(pass2, **patched) if patched else mock.MagicMock():
            return pass2.run(path, src, out_dir=os.path.join(self.d, "out"), summaries=False,
                             sound_fill=False, seg_seconds=seg_seconds)

    def held(self, src, ends=SECONDS, **kw):
        """The edition has the click that stays where the picture has it, and not the other."""
        out, report = self.render(src, **kw)
        self.assertIsNotNone(out, report.get("error"))
        sound = samples(out)
        found = clicks(sound)
        self.assertEqual(len(found), 1, found)
        self.assertAlmostEqual(found[0], HEARD, delta=0.012)         # E-AC3 smears a few ms
        self.assertAlmostEqual(len(sound) / float(SR), ends, delta=0.05)
        return report

    def test_sound_that_starts_late(self):
        self.held(self.film(sound=2.9))

    def test_sound_that_starts_before_the_picture(self):
        self.held(self.film(picture=1.9))

    def test_sound_that_starts_a_little_before_zero(self):
        self.held(self.film(sound=-0.044))

    def test_both_start_after_zero(self):
        self.held(self.film(picture=0.084, sound=0.084))

    def test_an_mp4(self):
        self.held(self.film(picture=0.083, codec=("aac",), ext="mp4"))

    def test_a_file_no_seek_is_exact_in_is_declined_before_it_is_scanned(self):
        """A transport stream has no index and an AVI no times. In the first a copied stretch had
        48 frames for 72 and the edge gate could not find the source's own frame; the second was
        one frame off. Either was learned after the whole encode."""
        for ext, picture in (("ts", ("copy",)), ("avi", ("mpeg4", "-q:v", "3"))):
            src = self.film(codec=("ac3",), ext=ext, picture_codec=picture)
            # Asked one at a time: a scan that isn't declined would load the real models.
            for ask in (lambda: self.render(src),
                        lambda: pass1.run(src, out_dir=os.path.join(self.d, "scan"))):
                out, report = ask()
                self.assertIsNone(out)
                self.assertIn("put it in an .mkv", report["error"])

    def test_a_hole_in_the_sound_moves_nothing_after_it(self):
        self.held(self.film(codec=("ac3",), bsf="noise=drop='between(pts*tb,1,3)'"))

    def test_sound_that_ends_before_the_picture(self):
        report = self.held(self.film(until=8.0), ends=8.0)
        self.assertIn("ends 2.0 s before the picture", report["stages"]["audio"]["length"])

    def test_short_sound_under_a_picture_that_starts_late(self):
        self.held(self.film(picture=1.9, until=8.0), ends=8.0)

    def test_a_word_muted_after_the_sound_has_ended(self):
        self.held(self.film(until=8.0), ends=8.0, tail_mute=True)

    def test_sound_that_runs_past_the_picture_ends_with_it(self):
        report = self.held(self.film(until=14.0))
        self.assertIn("4.0 s of sound after the last picture", report["stages"]["audio"]["length"])

    def test_a_track_that_stopped_early_is_still_refused(self):
        real = pass2.sound_track

        def cut_off(source, aidx, astream, spans, full, rate, out_dir, audio_path, **kw):
            got = real(source, aidx, astream, spans, full, rate, out_dir, audio_path, **kw)
            os.rename(audio_path, audio_path + ".whole.eac3")
            ffmpeg("-i", audio_path + ".whole.eac3", "-t", "6", "-c", "copy", audio_path)
            return got

        for until in (SECONDS, 8.0):
            out, report = self.render(self.film(until=until), sound_track=cut_off)
            self.assertIsNone(out)
            self.assertIn("refusing to mux", report["error"])
            shutil.rmtree(os.path.join(self.d, "out"))

    def test_the_scan_hears_the_film_on_the_same_clock(self):
        for kw in (dict(), dict(sound=2.9), dict(picture=1.9), dict(sound=-0.044),
                   dict(picture=0.083, codec=("aac",), ext="mp4"),
                   dict(sound=0.4, codec=("ac3",), ext="ts"),
                   dict(codec=("ac3",), bsf="noise=drop='between(pts*tb,1,3)'")):
            src, wav = self.film(**kw), os.path.join(self.d, "scan.wav")
            start = probe.video_stream(probe.probe(src)).get("start_time")
            ok, why = frames.extract_audio(src, wav, 0, picture_start=start)
            self.assertTrue(ok, why)
            found = clicks(samples(wav))
            self.assertEqual(len(found), 2, (kw, found))
            self.assertAlmostEqual(found[0], SWORN, delta=0.012, msg=str(kw))
            self.assertAlmostEqual(found[1], HEARD, delta=0.012, msg=str(kw))

    def every_picture(self, path):
        """Each frame of a film, small and grey, decoded from its beginning: nothing is sought."""
        raw = subprocess.run([versions.FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-fps_mode",
                              "passthrough", "-vf", "scale=32:18:flags=area,format=gray", "-f", "rawvideo",
                              "-"], stdout=subprocess.PIPE).stdout
        return [raw[i:i + 576] for i in range(0, len(raw), 576)]

    def same_pictures(self, src, black, **kw):
        out, report = self.render(src, black=black, **kw)
        self.assertIsNotNone(out, report.get("error"))
        theirs, ours = self.every_picture(src), self.every_picture(out)
        self.assertEqual(len(ours), len(theirs))
        for n, (a, b) in enumerate(zip(theirs, ours)):
            apart = sum(abs(x - y) for x, y in zip(a, b)) / 576.0
            if not black[0] <= n < black[1]:
                self.assertLess(apart, 1.5, "frame %d is another picture" % n)
        return report

    def test_a_picture_that_starts_late_keeps_every_frame_in_its_place(self):
        """A seek is counted from the FILE's start. 1.9 s late, every stretch but the first was
        45 frames early."""
        for late, sound in ((1.9, 0.0), (0.084, 0.0), (0.084, 0.084)):
            self.same_pictures(self.film(picture=late, sound=sound), (100, 130), seg_seconds=2)
            shutil.rmtree(os.path.join(self.d, "out"))

    def test_and_so_does_one_whose_stretches_are_copied(self):
        for late, sound in ((1.9, 0.0), (0.084, 0.0), (0.084, 0.084)):
            report = self.same_pictures(self.film(picture=late, sound=sound, of=self.copied), (100, 130))
            self.assertGreater(report["stages"]["plan"]["copy_frames"], 0)
            shutil.rmtree(os.path.join(self.d, "out"))

    def test_the_whole_film_check_reads_a_late_picture_right(self):
        src = self.film(picture=1.9)
        self.assertEqual(editioncheck._read(src, 150, RATE, versions.FFMPEG),
                         editioncheck._read(self.picture, 150, RATE, versions.FFMPEG))

    def test_the_mask_gate_reads_a_late_source_right(self):
        """It asks the source whether a point that reads black is dark there too."""
        rows = [{"moment": "m", "frame": 150, "role": "r%d" % i, "point": (x, 0.5),
                 "seconds": timing.seek_seconds(150, RATE)} for i, x in enumerate((.1, .3, .5, .7, .9))]
        got = [maskqc.read_probes(f, rows, (W, H, 0, 0), W, H) for f in (self.film(picture=1.9), self.picture)]
        self.assertEqual(len(got[1]), 5)
        self.assertEqual(got[0], got[1])

    STARTS = ((0.0, 0.0), (1.9, 0.0), (0.084, 0.084), (0.0, 0.4), (0.0, -0.044))

    def test_a_subtitle_is_on_it_too(self):
        """A line is held against the words heard, and printed on a black screen by its time."""
        for picture, sound in self.STARTS:
            said = os.path.join(self.d, "c.srt")
            with open(said, "w") as f:
                f.write("1\n00:00:%06.3f --> 00:00:%06.3f\nhere\n\n" % (5 + picture, 6 + picture))
            src = os.path.join(self.d, "s.mkv")
            ffmpeg("-itsoffset", picture, "-i", self.picture, "-itsoffset", sound, "-f", "lavfi", "-i",
                   "sine=d=12", "-i", said, "-map", "0:v", "-map", "1:a", "-map", "2:s", "-c:v", "copy",
                   "-c:a", "flac", "-c:s", "srt", "-metadata:s:s:0", "language=eng",
                   "-avoid_negative_ts", "disabled", src)
            j, work = probe.probe(src), tempfile.mkdtemp(dir=self.d)
            side = os.path.join(work, "subs", "sidecar")
            os.makedirs(side)
            shutil.copy(said, os.path.join(side, "Film.en.srt"))
            cues, _report = subtitles.read_all(
                src, j["streams"], work, versions.FFMPEG, None,
                run=lambda argv, abort: subprocess.run(argv, stderr=subprocess.PIPE, text=True),
                picture_start=probe.video_stream(j).get("start_time"))
            self.assertEqual(len(cues), 2, cues)
            for c in cues:
                self.assertAlmostEqual(c["start_cs"], 500, delta=2, msg=str((picture, sound, c)))
                self.assertAlmostEqual(c["end_cs"], 600, delta=2)

    def test_the_scan_s_small_copy_and_its_cuts_are_on_it_too(self):
        """The model is shown the small copy at frame / rate: 1.9 s off, it described the scene
        before the black screen."""
        cut = os.path.join(self.d, "cut.mkv")
        ffmpeg("-f", "lavfi", "-i", "color=black:s=%dx%d:r=%s:d=10,drawbox=c=white:t=fill:"
               "enable='gte(n,120)'" % (W, H, RATE), "-c:v", "libx264", "-preset", "ultrafast", cut)
        for picture, sound in self.STARTS:
            src, work = os.path.join(self.d, "f.mkv"), tempfile.mkdtemp(dir=self.d)
            ffmpeg("-itsoffset", picture, "-i", cut, "-itsoffset", sound, "-f", "lavfi", "-i", "sine=d=12",
                   "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "flac", "-avoid_negative_ts",
                   "disabled", src)
            vs = probe.video_stream(probe.probe(src))
            fdir, proxy, cuts = (os.path.join(work, n) for n in ("frames", "proxy.mp4", "cuts.txt"))
            os.makedirs(fdir)
            ok, why = frames.extract(src, fdir, proxy, os.path.join(work, "a.wav"), RATE, False, stride=12,
                                     cuts_file=cuts, pix_fmt=vs["pix_fmt"], asr_audio=False,
                                     picture_start=vs.get("start_time"))
            self.assertTrue(ok, why)
            ok, why = frames.sample_consistency(fdir, 12, RATE, vs["time_base"], vs.get("start_time"))
            self.assertTrue(ok, why)
            with open(cuts) as f:
                found = shots.parse_cuts(f.read(), RATE, vs["time_base"], vs.get("start_time") or 0)
            self.assertEqual(max(found, key=lambda c: c[1])[0], 120, (picture, sound))
            for frame, bright in ((112, False), (128, True)):
                grey = subprocess.run(
                    [versions.FFMPEG, "-v", "error", "-ss", "%.3f" % (frame * 1001 / 24000.0), "-i", proxy,
                     "-frames:v", "1", "-vf", "scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                    stdout=subprocess.PIPE).stdout
                self.assertEqual(grey[0] > 128, bright, (picture, sound, frame))


if __name__ == "__main__":
    unittest.main()
