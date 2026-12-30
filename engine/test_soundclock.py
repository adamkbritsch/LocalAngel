# PARTS 4
"""The sound and the picture on one clock, the picture's (render.on_picture_clock).

MEASURED 2026-12-28 on the headers of 790 of Adam's films: 110 were refused because their sound
does not start at 0 (Requiem for a Dream 2.9 s, Live and Let Die 3.8 s), and 214 end their sound
more than 50 ms before or after the picture and were refused AFTER the whole encode (The Iron
Claw 51 s before it, Don't Look Up 294 s after). 36 have a picture that starts after 0, two of
them by 1.9 s: those were made, with the sound that far off the picture and nothing to say so.

Every film here has a click at a known moment OF THE PICTURE and is put through the real thing."""

import array
import collections
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import wave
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


def setUpModule():
    """No render here says anything: the real voice model started for every small film, ten seconds
    each, on whatever machine the suites run on (2026-12-29). test_voices.py is where it is tested."""
    p = mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test"))
    p.start()
    unittest.addModuleCleanup(p.stop)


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
        self.assertEqual(cmd[cmd.index("-filter_complex") + 1], "[dec:0]C[a]")
        self.assertNotIn("-copyts", render.build_audio_command("ffmpeg", "f", 0, [], "o", RATE))


    def test_the_fill_and_the_voices_hear_the_track_on_it_too(self):
        """They are given the track's own description, and the clock rides on it (pass2)."""
        fill = soundfill.build_decode_command("ffmpeg", "f.mkv", 0, [(1.0, 2.0)], [], "5.1", "p", "t",
                                              [(0, 9)], clock="C")
        said = voices.build_decode_command("ffmpeg", "f.mkv", 0, "5.1", 6, [(1.0, 2.0)], "o", clock="C")
        for cmd in (fill, said):
            self.assertLess(cmd.index("-copyts"), cmd.index("-i"))
        self.assertTrue(fill[fill.index("-filter_complex") + 1].startswith("[dec:0]C,aformat="))
        self.assertTrue(said[said.index("-filter_complex") + 1].startswith("[dec:0]C,"))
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
def dovi(*args):
    subprocess.run([versions.DOVI_TOOL] + list(args), check=True, stdout=subprocess.DEVNULL)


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

    PQ = (":colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:max-cll=1000,400:"
          "master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)")

    @classmethod
    def headless(cls, vision=False, mastering=True, then=None):
        """A film cut at an open keyframe, as a disc's or a rip's opening can be: the pictures shown
        before that keyframe lean on ones that are gone, and nothing can decode them. With
        `vision` it is Dolby Vision, and each frame's metadata names a number of its own.
        `then`: a film with closed keyframes, which takes over at its second keyframe."""
        d = tempfile.mkdtemp(dir=cls.made)
        whole, raw, cut, out = [os.path.join(d, n) for n in ("w.mkv", "w.hevc", "c.hevc", "c.mkv")]
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=12" % (W, H, RATE), "-c:v", "libx265",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params",
               "log-level=error:keyint=48:min-keyint=48:scenecut=0:open-gop=1:bframes=4"
               + (cls.PQ if vision else ""), whole)
        ffmpeg("-i", whole, "-c", "copy", "-bsf:v", "hevc_mp4toannexb", "-f", "hevc", raw)
        if vision:
            spec, rpu, plain, raw = [os.path.join(d, n) for n in ("r.json", "r.bin", "w.hevc", "v.hevc")]
            with open(spec, "w") as f:
                json.dump({"cm_version": "V29", "length": 288, "level6": {
                    "max_display_mastering_luminance": 1000, "min_display_mastering_luminance": 1,
                    "max_content_light_level": 1000, "max_frame_average_light_level": 400},
                    "shots": [{"start": i, "duration": 1, "metadata_blocks": [{"Level1": {
                        "min_pq": 0, "max_pq": 2100 + i, "avg_pq": 1500}}]} for i in range(288)]}, f)
            dovi("generate", "-j", spec, "-o", rpu)
            dovi("inject-rpu", "-i", plain, "--rpu-in", rpu, "-o", raw)
        with open(raw, "rb") as f:
            nals = [n for n in f.read().split(b"\x00\x00\x01") if n.strip(b"\x00")]
        kinds = [n[0] >> 1 & 63 for n in nals]
        head = [nals[kinds.index(k)] for k in (32, 33, 34)]
        if mastering:
            head += [n for n, k in zip(nals[:10], kinds) if k == 39]
        first = kinds.index(21)
        after = kinds.index(21, first + 1) if then else None
        with open(cut, "wb") as f:
            f.write(b"".join(b"\x00\x00\x01" + n for n in head + nals[first:after]))
        if then:
            ffmpeg("-i", then, "-c", "copy", "-bsf:v", "hevc_mp4toannexb", "-f", "hevc", cut + "2")
            with open(cut, "ab") as f, open(cut + "2", "rb") as rest:
                f.write(rest.read())
        subprocess.run([versions.MKVMERGE, "-q", "-o", out, "--default-duration",
                        "0:%sfps" % RATE, cut], check=True)
        return out

    @staticmethod
    def brightest(path):
        """Each frame's own number in a film's Dolby Vision metadata (headless)."""
        rpu, out = path + ".rpu", path + ".json"
        dovi("extract-rpu", "-i", path, "-o", rpu)
        dovi("export", "-i", rpu, "-d", "all=" + out)
        with open(out) as f:
            return [int(n) for n in re.findall(r'"max_pq":\s*(\d+)', f.read())]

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
        dv = probe.dv_info(vs)
        sm["media"]["dv_profile"] = probe.dv_profile_string(dv[0], dv[1]) if dv else None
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

    def changing(self, a=63, b=172, until=SECONDS):
        """A film whose sound is 5.1, then three speakers, then 5.1 again from those blocks on (32 ms each).
        Every speaker has all of it."""
        src = self.film(until=until)
        whole = os.path.join(self.d, "whole.ac3")
        with open(whole, "wb") as out:
            for lo, hi, layout, n in ((0, a, "5.1", 6), (a, b, "3.0", 3), (b, 10 ** 6, "5.1", 6)):
                part = os.path.join(self.d, "part.ac3")
                if lo * 0.032 < until:
                    ffmpeg("-i", src, "-map", "0:a:0", "-af", "atrim=start_sample=%d:end_sample=%d,asetpts=N/SR/TB,"
                           "pan=%s|%s" % (lo * 1536, hi * 1536, layout, "|".join("c%d=c0" % i for i in range(n))),
                           "-c:a", "ac3", part)
                    with open(part, "rb") as f:
                        out.write(f.read())
        path = os.path.join(self.d, "Changing (2020).mkv")
        ffmpeg("-i", src, "-i", whole, "-map", "0:v", "-map", "1:a", "-c", "copy", "-metadata:s:a:0",
               "language=eng", path)
        return path

    def test_sound_that_changes_its_kind_on_the_way(self):
        """ffmpeg makes its filters anew at such a place, and the new ones began at 0 again: up to 932 s of
        silence there and everything after it that late. Pulp Fiction's track does it with its very last
        packet, and was refused once its picture and all its voices were made (2026-12-29)."""
        self.held(self.changing())

    def test_and_with_its_last_block(self):
        self.held(self.changing(a=312, b=10 ** 5))

    def test_the_scan_hears_such_a_film_on_the_same_clock(self):
        src, wav, box = self.changing(), os.path.join(self.d, "scan.wav"), os.path.join(self.d, "frames")
        ok, why = frames.extract_audio(src, wav, 0)
        self.assertTrue(ok, why)
        os.makedirs(box)
        proxy, both = os.path.join(self.d, "proxy.mp4"), os.path.join(self.d, "both.wav")
        subprocess.run(frames.build_extract_command(versions.FFMPEG, src, box, proxy, both, 12, False,
                                                    hwaccel=False), check=True)
        for path in (wav, both, proxy):
            found = clicks(samples(path))
            self.assertEqual(len(found), 2, (path, found))
            self.assertAlmostEqual(found[0], SWORN, delta=0.03, msg=path)
            self.assertAlmostEqual(found[1], HEARD, delta=0.03, msg=path)

    def test_the_scan_folds_an_ac3_track_as_the_track_itself_says(self):
        """It carries how loud each speaker is in a fold, and the samples it is decoded to don't."""
        src, wav = os.path.join(self.d, "Film (2020).mkv"), os.path.join(self.d, "scan.wav")
        ffmpeg("-f", "lavfi", "-i", "aevalsrc=%s:c=5.1:s=%d:d=3" % (
            "|".join("0.2*sin(2*PI*%d*t)" % f for f in (200, 300, 400, 50, 600, 700)), SR), "-c:a", "ac3", src)
        ok, why = frames.extract_audio(src, wav, 0)
        self.assertTrue(ok, why)
        plain = subprocess.run([versions.FFMPEG, "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", "-f", "s16le",
                                "-"], stdout=subprocess.PIPE, check=True).stdout
        with wave.open(wav) as f:
            heard = f.readframes(f.getnframes())
        self.assertEqual(len(heard), len(plain))
        self.assertEqual(heard, plain)

    def test_and_so_do_the_fill_and_the_voices(self):
        src, clock = self.changing(), render.on_picture_clock(0, SECONDS)
        pcm, taken, said, only = [os.path.join(self.d, n) for n in ("p", "t", "s", "o")]
        at = soundfill.frame_ranges([(int(SWORN * SR), int(SWORN * SR) + 4800)])
        subprocess.run(soundfill.build_decode_command(versions.FFMPEG, src, 0, [(SWORN - .1, SWORN + .2)], [],
                                                      "5.1", pcm, taken, at, clock=clock), check=True)
        subprocess.run(voices.build_decode_command(versions.FFMPEG, src, 0, "5.1", 6, [(SWORN - .1, SWORN + .2)],
                                                   said, clock=clock, listen=([(3.5, 4.5)], only)), check=True)
        heard = {}
        for path, kind, n, rate in ((pcm, "f", 6, SR), (taken, "f", 6, SR), (said, "h", 1, voices.SAMPLE_RATE),
                                    (only, "h", 1, voices.SAMPLE_RATE)):
            x = array.array(kind)
            with open(path, "rb") as f:
                x.frombytes(f.read())
            full = 1.0 if kind == "f" else 32768.0
            loud = [max(abs(v) for v in x[i:i + n]) / full > 0.25 for i in range(0, len(x), n)]
            heard[path] = (len(x) / n / float(rate), [i / float(rate) for i, v in enumerate(loud)
                                                      if v and not any(loud[max(0, i - rate // 4):i])])
        self.assertAlmostEqual(heard[pcm][0], SECONDS, delta=0.03)
        self.assertAlmostEqual(heard[taken][0], sum(b - a for a, b in at) * soundfill.FRAME / float(SR), delta=0.001)
        self.assertEqual(len(heard[taken][1]), 1, "the film's own sound under the mute")
        for path, where in ((pcm, HEARD), (said, HEARD), (only, SWORN)):
            self.assertEqual(len(heard[path][1]), 1, (path, heard[path]))
            self.assertAlmostEqual(heard[path][1][0], where, delta=0.012)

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
            if not black or not black[0] <= n < black[1]:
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

    def test_a_film_that_opens_with_pictures_nobody_can_decode_is_made(self):
        """About 8 of 790 films, Shrek 2 and Baby Driver among them: refused after their scan,
        "the decoder produced 240 frames, expected 242"."""
        src = self.film(of=self.headless(), codec=("ac3",))
        self.assertEqual(probe.packet_frame_count(src), len(self.every_picture(src)))
        for black in ((100, 130), (0, 30)):
            self.same_pictures(src, black, seg_seconds=3)
        report = self.same_pictures(src, None)
        self.assertEqual(report["stages"]["plan"]["encode_frames"], 0, "nothing in it is black")

    def test_such_a_film_is_still_copied_where_its_keyframes_are_closed(self):
        src = self.film(of=self.headless(then=self.copied), codec=("ac3",))
        report = self.same_pictures(src, (150, 160))
        self.assertGreater(report["stages"]["plan"]["copy_frames"], 100)

    def test_dolby_vision_with_no_mastering_display_is_made(self):
        """6 of 619 such films, The Sword in the Stone among them: x265 will not open for one
        ("requires Mastering display color volume information"), and it hung instead of ending."""
        src = self.headless(vision=True, mastering=False)
        self.assertEqual(render.source_mastering(src), (None, None, ""))
        out, report = self.render(src, black=(100, 130), seg_seconds=3)
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual(self.brightest(out), self.brightest(src)[-len(self.every_picture(src)):])
        self.assertEqual(render.source_mastering(out), (None, None, ""), "none is made up")

    def test_its_dolby_vision_metadata_stays_with_its_own_frames(self):
        src = self.headless(vision=True)
        self.assertIsNotNone(render.source_mastering(src)[0])
        theirs, shown = self.brightest(src), len(self.every_picture(src))
        self.assertEqual(theirs, list(range(theirs[0], theirs[0] + len(theirs))))
        self.assertLess(shown, len(theirs))
        for black in ((100, 130), None):
            out, report = self.render(src, black=black, seg_seconds=3)
            self.assertIsNotNone(out, report.get("error"))
            self.assertEqual(self.brightest(out), theirs[-shown:])

    def test_metadata_that_came_out_short_is_read_out_again(self):
        """It was kept, and the film was refused at the same place at every further try."""
        src = self.film(of=self.headless(vision=True), codec=("ac3",))
        out, report = self.render(src, black=(100, 130), seg_seconds=3)
        self.assertIsNotNone(out, report.get("error"))
        rpu = os.path.join(os.path.dirname(out), "rpu.bin")
        cut = os.path.join(self.d, "cut.json")
        with open(cut, "w") as f:
            json.dump({"remove": ["0-9"]}, f)
        whole = render.rpu_frame_count(rpu)
        dovi("editor", "-i", rpu, "-j", cut, "-o", rpu + "s")
        os.replace(rpu + "s", rpu)
        self.assertEqual(render.rpu_frame_count(rpu), whole - 10)
        for name in os.listdir(os.path.dirname(out)):
            if name.endswith(pass2.VERIFIED_SUFFIX):
                os.unlink(os.path.join(os.path.dirname(out), name))
        again, report = self.render(src, black=(100, 130), seg_seconds=3)
        self.assertIsNotNone(again, report.get("error"))
        self.assertEqual(render.rpu_frame_count(rpu), whole)

    def layered(self, dual=True):
        """A film off a disc: closed keyframes, and its Dolby Vision in two layers (Profile 7), or, not
        `dual`, its first layer alone with the disc's metadata as it was, which its file calls 8.6."""
        base, second, rpu, raw, path = [os.path.join(self.d, x) for x in
                                        ("b.hevc", "e.hevc", "r.bin", "raw.hevc", "Disc.mkv")]
        for size, out in (("%dx%d" % (W, H), base), ("%dx%d" % (W // 2, H // 2), second)):
            ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%s:r=%s:d=10" % (size, RATE), "-c:v", "libx265",
                   "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params",
                   "log-level=error:keyint=24:min-keyint=24:scenecut=0:open-gop=0" + self.PQ, out)
        with open(os.path.join(self.d, "g.json"), "w") as f:
            json.dump({"cm_version": "V29", "length": probe.packet_frame_count(base), "level2": [],
                       "level6": {"max_display_mastering_luminance": 1000,
                                  "min_display_mastering_luminance": 1,
                                  "max_content_light_level": 1000,
                                  "max_frame_average_light_level": 400}}, f)
        dovi("generate", "-j", f.name, "-o", rpu)
        with open(os.path.join(self.d, "m.json"), "w") as f:
            json.dump({"mode": 1}, f)
        dovi("editor", "-i", rpu, "-j", f.name, "-o", rpu + "7")
        dovi("inject-rpu", "-i", second if dual else base, "--rpu-in", rpu + "7", "-o",
             second + "r" if dual else raw)
        if dual:
            dovi("mux", "--bl", base, "--el", second + "r", "-o", raw)
        subprocess.run([versions.MKVMERGE, "-q", "-o", path, "--default-duration",
                        "0:24000/1001p", raw], check=True)
        if not dual:
            with open(path, "rb") as f:
                film = f.read()
            at = film.index(b"\x41\xed\x98\x01\x00") + 3 + 2          # its Dolby Vision record
            self.assertEqual(film[at] >> 1, 7)
            with open(path, "wb") as f:
                f.write(film[:at] + bytes([8 << 1 | film[at] & 1, film[at + 1] & 0xfd,
                                           6 << 4 | film[at + 2] & 15]) + film[at + 3:])
        return self.film(of=path, codec=("ac3",))

    def one_layer(self, path):
        """Every picture's metadata is single-layer 8.1, and nothing of a second layer is left."""
        raw, out = os.path.join(self.d, "o.hevc"), os.path.join(self.d, "o.json")
        ffmpeg("-i", path, "-map", "0:v:0", "-c", "copy", raw)
        with open(raw, "rb") as f:
            kinds = collections.Counter((x[0] >> 1) & 63 for x in f.read().split(b"\0\0\1")[1:])
        self.assertEqual((kinds[62], kinds[63]), (len(self.every_picture(path)), 0))
        dovi("extract-rpu", "-i", raw, "-o", out + ".bin")
        dovi("export", "-i", out + ".bin", "-d", "all=" + out)
        with open(out) as f:
            self.assertEqual({x["dovi_profile"] for x in json.load(f)}, {8})

    def test_a_dual_layer_disc_becomes_one_layer_in_its_copied_stretches_too(self):
        """A Profile 7 film (Venom: The Last Dance) kept its second layer in every stretch that was
        copied, and the edition was refused at the very end: "expected DV 8.1, got 7" (2026-12-29)."""
        src = self.layered()
        self.assertEqual(probe.dv_info(probe.video_stream(probe.probe(src)))[:3], (7, 6, True))
        report = self.same_pictures(src, (100, 130))
        self.assertGreater(report["stages"]["plan"]["copy_frames"], 100)
        self.one_layer(report["output"])

    def test_a_disc_s_base_layer_with_its_metadata_beside_it_is_made(self):
        """8.6: a disc's own HDR10 picture in one layer, refused as "not PQ", which it is."""
        src = self.layered(dual=False)
        self.assertEqual(probe.dv_info(probe.video_stream(probe.probe(src)))[:3], (8, 6, False))
        self.one_layer(self.same_pictures(src, (100, 130))["output"])

    def test_dolby_vision_in_an_mp4_is_made(self):
        """dovi_tool reads a raw stream or an .mkv, nothing else: a film in an .mp4 was scanned whole and
        then refused, "Invalid input file type" (2026-12-30, an episode's ninety seconds)."""
        film, src = self.layered(dual=False), os.path.join(self.d, "Film.mp4")
        ffmpeg("-i", film, "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-strict", "unofficial",
               "-tag:v", "hvc1", src)
        self.assertEqual(probe.dv_info(probe.video_stream(probe.probe(src)))[:3], (8, 6, False))
        self.one_layer(self.same_pictures(src, (100, 130))["output"])

    def strayed(self):
        """A film joined from parts, each ending "picture, the next part's headers, that picture's own
        metadata": those headers and the metadata lie in a packet that holds no picture. Each frame's
        metadata names a number of its own (headless)."""
        base, spec, rpu, raw, out = [os.path.join(self.d, x) for x in ("b.hevc", "g.json", "r.bin", "raw.hevc", "Joined.mkv")]
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=10" % (W, H, RATE), "-c:v", "libx265", "-preset",
               "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error:keyint=24:min-keyint=24:"
               "scenecut=0:open-gop=0:repeat-headers=1:bframes=0" + self.PQ, base)
        n = render.hevc_frame_count(base)
        with open(spec, "w") as f:
            json.dump({"cm_version": "V29", "length": n, "level6": {
                "max_display_mastering_luminance": 1000, "min_display_mastering_luminance": 1,
                "max_content_light_level": 1000, "max_frame_average_light_level": 400},
                "shots": [{"start": i, "duration": 1, "metadata_blocks": [{"Level1": {
                    "min_pq": 0, "max_pq": 2100 + i, "avg_pq": 1500}}]} for i in range(n)]}, f)
        dovi("generate", "-j", spec, "-o", rpu)
        dovi("inject-rpu", "-i", base, "--rpu-in", rpu, "-o", raw)
        with open(raw, "rb") as f:
            nals = [x for x in re.split(b"\0\0\0\1|\0\0\1", f.read()) if x and x[0] >> 1 != 35]
        parts, files = [], []
        for x in nals:
            if x[0] >> 1 == 32:
                parts.append([])
            parts[-1].append(x)
        for i, part in enumerate(parts):
            if i + 1 < len(parts):
                part = part[:-1] + parts[i + 1][:3] + part[-1:]
            name = os.path.join(self.d, "p%d" % i)
            with open(name + ".hevc", "wb") as f:
                f.write(b"".join(b"\0\0\0\1" + x for x in part))
            subprocess.run([versions.MKVMERGE, "-q", "-o", name + ".mkv", "--default-duration", "0:24000/1001p",
                            name + ".hevc"], check=True)
            files += (["+"] if i else []) + [name + ".mkv"]
        subprocess.run([versions.MKVMERGE, "-q", "-o", out + "1.mkv"] + files, check=True)
        # such a packet has the next picture's time, and the pictures run evenly past it
        ffmpeg("-i", out + "1.mkv", "-map", "0:v:0", "-c", "copy", "-bsf:v",
               "setts=ts=round((24*floor(N/25)+mod(N\\,25))*1001/24000/TB)", out)
        return self.film(of=out, codec=("ac3",)), n

    def mixed(self, last="open-gop=0:bframes=4"):
        """A film some of whose keyframes are open: 240 frames with closed ones, 240 with open ones, and 240 with
        closed ones again. A keyframe every 48."""
        raw, out = os.path.join(self.d, "mixed.hevc"), os.path.join(self.d, "mixed.mkv")
        with open(raw, "wb") as f:
            for i, kind in enumerate(("open-gop=0:bframes=4", "open-gop=1:bframes=4", last)):
                part = os.path.join(self.d, "m%d.hevc" % i)
                ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=10" % (W, H, RATE), "-vf", "hue=h=%d" % (90 * i),
                       "-frames:v", 240, "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params",
                       "log-level=error:keyint=48:min-keyint=48:scenecut=0:repeat-headers=1:" + kind, part)
                with open(part, "rb") as p:
                    f.write(p.read())
        # joined by mkvmerge: ffmpeg loses the pictures' times where the parts' own order changes
        subprocess.run([versions.MKVMERGE, "-q", "-o", out, "--default-duration", "0:24000/1001p", raw, "--no-video",
                        self.film(codec=("ac3",), until=30.0)], check=True)
        return out

    def test_an_open_keyframe_inside_a_copied_stretch_does_no_harm(self):
        """Back to the Future: refused in the middle of its render for one, where nothing was joined. Both ends
        of a copied stretch lie at closed ones, wherever the black is (2026-12-30)."""
        src = self.mixed()
        self.assertEqual(probe.keyframes(src, RATE, "1/1000"), [0, 48, 96, 144, 192, 240, 480, 528, 576, 624, 672])
        for black, encoded in (((100, 130), 48), ((290, 300), 240), ((500, 600), 144)):
            report = self.same_pictures(src, black)
            self.assertEqual(report["stages"]["plan"]["encode_frames"], encoded)
            self.assertNotIn("not_copied", report)
            shutil.rmtree(os.path.join(self.d, "out"))

    def test_but_not_where_the_films_headers_change(self):
        """ffmpeg puts the FILE's headers before every keyframe it copies. Where the film's own are others there,
        the decoder starts anew at each and drops the pictures that lean on what came before: 720
        packets, 712 pictures, and no gate counts pictures. Such a film is re-encoded whole."""
        src = self.mixed(last="open-gop=1:bframes=0")
        report = self.same_pictures(src, (100, 130), seg_seconds=3)
        self.assertEqual(report["stages"]["plan"]["copy_frames"], 0)
        self.assertIn("cannot be joined", report["not_copied"])

    def test_metadata_in_a_packet_without_a_picture_stays_with_its_picture(self):
        """The Back to the Future films, about once in ten seconds: every count of packets was too high, and
        dovi_tool threw those pictures' metadata away ("rpu 2380 != source 2414", 2026-12-30)."""
        src, n = self.strayed()
        self.assertEqual(len(self.every_picture(src)), n)
        self.assertEqual(probe.packet_frame_count(src), n)
        for black in ((100, 130), None):
            report = self.same_pictures(src, black, seg_seconds=3)
            self.assertGreater(report["stages"]["plan"]["copy_frames"], 100)
            self.one_layer(report["output"])
            self.assertEqual(self.brightest(report["output"]), list(range(2100, 2100 + n)))

    def test_a_film_that_misnames_its_rate_is_worked_at_the_one_it_runs_at(self):
        """8 of 790 films say 500/21 (42 ms a frame) and run at 24000/1001: declined until now."""
        long = os.path.join(self.d, "l.mkv")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=20" % (W, H, RATE), "-c:v", "libx265",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params",
               "log-level=error:keyint=240:min-keyint=24:open-gop=0", long)
        src = self.film(of=long, codec=("ac3",))
        with open(src, "rb") as f:
            film = f.read()
        said, says = [b"\x23\xe3\x83\x84" + n.to_bytes(4, "big") for n in (41708333, 42000000)]
        self.assertEqual(film.count(said), 1)
        with open(src, "wb") as f:
            f.write(film.replace(said, says))
        declared = probe.video_stream(probe.probe(src))["r_frame_rate"]
        self.assertEqual(declared, "500/21")
        n = probe.packet_frame_count(src)
        self.assertEqual(probe.true_rate(src, declared, n), (RATE, ""))
        self.same_pictures(src, (400, 430))

    def test_the_same_opening_in_an_h264_film(self):
        whole, cut = os.path.join(self.d, "w.mkv"), os.path.join(self.d, "c.mkv")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=6" % (W, H, RATE), "-c:v", "libx264", "-preset",
               "veryfast", "-x264-params", "keyint=48:min-keyint=48:scenecut=0:open-gop=1:bframes=4", whole)
        subprocess.run([versions.MKVMERGE, "-q", "-o", cut, "--split", "parts:2.01s-", whole], check=True)
        self.assertEqual(probe.packet_frame_count(cut), len(self.every_picture(cut)))

    def test_the_same_opening_where_the_packets_times_do_not_tell(self):
        """ffmpeg copied an MPEG-2 disc's middle: the pictures that lean on ones that are gone got the
        first one's time, so nothing seemed to be shown before it ("the decoder produced 2164 frames,
        expected 2166", 2026-12-30). A VC-1 film's packets have hardly any times at all."""
        whole, cut = os.path.join(self.d, "w.mkv"), os.path.join(self.d, "c.mkv")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=%s:d=14" % (W, H, RATE), "-c:v", "mpeg2video", "-g", 24,
               "-bf", 2, "-b:v", "3M", whole)
        ffmpeg("-ss", 2.5, "-i", whole, "-c", "copy", cut)
        said = probe.parse_times(subprocess.run(probe.build_opening_command(probe.FFPROBE, cut),
                                                stdout=subprocess.PIPE, universal_newlines=True).stdout)
        self.assertEqual(said[0], said[1], "the film this test is about")
        self.assertEqual(probe.packet_frame_count(cut), len(self.every_picture(cut)))
        self.same_pictures(self.film(of=cut, codec=("ac3",)), (100, 130))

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
