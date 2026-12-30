# PARTS 3
"""Films that are not Dolby Vision, all the way through the renderer.

On 2026-12-28 Adam's library held 1,021 film files: 619 Dolby Vision, 137 HDR10 and 265 plain
(SDR). The renderer had made editions of the first kind only. An HDR10 film died on
`dv[0]` of a None, after its download and its scan; a plain one was refused at the same point. Every
piece had passing tests; no test had put such a film through pass2.run. These do, with a real
decoder and a real encoder, on films a few seconds long."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import pass2
import probe
import render
import segmap
import settings
import versions

PQ = ("colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:"
      "master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):"
      "max-cll=1000,400")
RATE = "24000/1001"
W, H = 640, 360


def setUpModule():
    """No render here says anything: the real voice model started for every small film, ten seconds
    each, on whatever machine the suites run on (2026-12-29). test_voices.py is where it is tested."""
    p = mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test"))
    p.start()
    unittest.addModuleCleanup(p.stop)


def stream(**kw):
    s = {"codec_name": "hevc", "pix_fmt": "yuv420p10le", "color_transfer": "smpte2084",
         "color_primaries": "bt2020", "color_space": "bt2020nc", "color_range": "tv"}
    s.update(kw)
    return dict((k, v) for k, v in s.items() if v is not None)


SDR = dict(codec_name="h264", pix_fmt="yuv420p", color_transfer="bt709", color_primaries="bt709",
           color_space="bt709")
UNLABELLED = dict(SDR, color_transfer=None, color_primaries=None, color_space=None, color_range=None)


class PictureVerdictTests(unittest.TestCase):
    def verdict(self, **kw):
        return probe.picture_verdict(stream(**kw))

    def test_hdr10_without_dolby_vision_is_taken_as_hdr10(self):
        ok, why, colours = self.verdict()
        self.assertTrue(ok, why)
        self.assertEqual(colours, {"primaries": "bt2020", "transfer": "smpte2084",
                                   "matrix": "bt2020nc"})

    def test_a_plain_film_is_taken_with_its_own_colours(self):
        ok, why, colours = self.verdict(**SDR)
        self.assertTrue(ok, why)
        self.assertEqual(colours, {"primaries": "bt709", "transfer": "bt709", "matrix": "bt709"})

    def test_a_film_that_names_no_colours_is_given_none(self):
        """156 of the library's 265 plain films. A player assumes something for the original;
        an edition that also says nothing is assumed the same."""
        ok, why, colours = self.verdict(**UNLABELLED)
        self.assertTrue(ok, why)
        self.assertEqual(colours, {"primaries": None, "transfer": None, "matrix": None})
        self.assertTrue(self.verdict(**dict(UNLABELLED, codec_name="hevc", pix_fmt="yuv420p10le"))[0])
        self.assertEqual(self.verdict(**dict(SDR, color_transfer="unknown"))[2]["transfer"], None)

    def test_what_cannot_be_shown_honestly_is_refused_with_its_reason(self):
        for kw, word in ((dict(SDR, color_range="pc"), "full"),
                         (dict(SDR, pix_fmt="yuvj420p"), "full"),
                         (dict(SDR, field_order="tt"), "interlaced"),
                         (dict(SDR, pix_fmt="yuv422p10le"), "4:2:0"),
                         (dict(color_transfer="arib-std-b67"), "HLG"),
                         (dict(color_transfer="linear"), "linear"),
                         # wide colour with no curve named: it could be HDR, and nothing says
                         (dict(color_transfer=None), "bt2020")):
            ok, why, colours = self.verdict(**kw)
            self.assertFalse(ok, kw)
            self.assertIsNone(colours)
            self.assertIn(word, why)
            self.assertPlain(why)
        self.assertTrue(self.verdict(**dict(SDR, field_order="progressive"))[0])

    def assertPlain(self, why):
        """The page shows it to whoever pressed Activate: no names of our tools, our flags or our gates."""
        for word in ("renderer", "encoder", "smpte", "PQ", "RPU", "base layer", "tone curve", "re-tagged", "refus", "ship", "arib"):
            self.assertNotIn(word, why)

    def test_a_dolby_vision_that_cannot_be_made_says_which_copy_can(self):
        for profile, compat, name in ((5, 0, "Dolby Vision 5"), (8, 4, "Dolby Vision 8.4"), (8, 2, "Dolby Vision 8.2"), (9, 2, "Dolby Vision 9")):
            ok, why, _c = self.verdict(side_data_list=[{"side_data_type": "DOVI configuration record", "dv_profile": profile, "dv_bl_signal_compatibility_id": compat}])
            self.assertFalse(ok)
            self.assertIn(name + ",", why)
            self.assertIn("a copy in HDR10 or Dolby Vision 8.1", why)
            self.assertPlain(why)

    def test_one_that_contradicts_itself_is_not_told_to_be_what_it_is(self):
        """Dolby Vision 8.1 over colours that are named plain ones (a film of the library, 2026-12-30)."""
        ok, why, _c = self.verdict(color_transfer="bt709", side_data_list=[
            {"side_data_type": "DOVI configuration record", "dv_profile": 8, "dv_bl_signal_compatibility_id": 1}])
        self.assertFalse(ok)
        self.assertIn("says two things about its colours, Dolby Vision 8.1 and bt709", why)
        self.assertPlain(why)

    def test_dolby_vision_is_judged_as_it_always_was(self):
        def dv(profile, compat, **kw):
            return self.verdict(side_data_list=[{"side_data_type": "DOVI configuration record",
                                                 "dv_profile": profile,
                                                 "dv_bl_signal_compatibility_id": compat}], **kw)
        self.assertTrue(dv(8, 1)[0])
        self.assertTrue(dv(7, 6)[0])
        self.assertFalse(dv(5, 0, color_transfer=None)[0])
        self.assertFalse(dv(8, 1, color_transfer="bt709")[0])

    def test_only_a_picture_like_the_encoders_is_copied(self):
        """A stream cannot change its codec or its depth halfway through."""
        self.assertTrue(probe.copyable(stream()))
        self.assertTrue(probe.copyable(stream(color_transfer=None)))
        for kw in (SDR, dict(pix_fmt="yuv420p"), dict(codec_name="av1")):
            self.assertFalse(probe.copyable(stream(**kw)), kw)


class EncoderColourTests(unittest.TestCase):
    def flags(self, **kw):
        cmd = render.build_x265_command("x265", None, "o.hevc", 60, **kw)
        return dict((f, cmd[cmd.index(f) + 1]) for f in ("--colorprim", "--transfer", "--colormatrix")
                    if f in cmd)

    def test_the_encoder_names_the_films_own_colours_and_no_others(self):
        hdr = {"--colorprim": "bt2020", "--transfer": "smpte2084", "--colormatrix": "bt2020nc"}
        self.assertEqual(self.flags(), hdr)
        self.assertEqual(self.flags(colours=probe.PQ_COLOURS), hdr)
        self.assertEqual(self.flags(colours={"primaries": "bt709", "transfer": None,
                                             "matrix": "bt709"}),
                         {"--colorprim": "bt709", "--colormatrix": "bt709"})
        self.assertEqual(self.flags(colours={"primaries": None, "transfer": None, "matrix": None}), {})


class NameTests(unittest.TestCase):
    def test_a_re_encoded_films_name_says_what_the_edition_is(self):
        for name, want in (
                ("Klaus (2019) [2160p WEBRip x264 DDP 5.1].mkv",
                 "Klaus (2019) {edition-Filtered PG} [2160p WEBRip HEVC 10bit DDP 5.1].mkv"),
                ("Rush Hour (1998) [1080p BluRay REMUX VC1 DTS-HD MA 7.1]-decibeL.mkv",
                 "Rush Hour (1998) {edition-Filtered PG} [1080p BluRay REMUX HEVC 10bit DDP 5.1]-decibeL.mkv"),
                ("Some Film (2001) [1080p BluRay H.264 8bit AC3 5.1].mkv",
                 "Some Film (2001) {edition-Filtered PG} [1080p BluRay HEVC 10bit DDP 5.1].mkv")):
            self.assertEqual(render.edition_name(name, "PG").replace(" {edition-Filtered PG}", ""),
                             want.replace(" {edition-Filtered PG}", ""))

    def test_a_name_that_was_right_is_left_alone(self):
        for name in ("Zoolander (2001) [1080p WEB-DL HEVC 10bit AC3 5.1].mkv", "AV1 (2020).mkv",
                     "x264 The Movie (2020) [1080p HEVC AAC 5.1].mkv"):
            out = render.edition_name(name, "PG")
            self.assertEqual(out.replace(" {edition-Filtered PG}", "").replace("DDP 5.1", "*"),
                             name.replace("AC3 5.1", "*").replace("AAC 5.1", "*"))


@unittest.skipUnless(all(os.path.exists(t) for t in (versions.FFMPEG, versions.X265,
                                                     versions.MKVMERGE)), "needs the real tools")
class WholeRenderTests(unittest.TestCase):
    """A film a few seconds long, through pass2.run, with every gate."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(setattr, settings, "STATE_DIR", settings.STATE_DIR)
        settings.STATE_DIR = os.path.join(self.d, "state")        # never the live ~/.expurgate

    def film(self, name, video, seconds=14):
        path = os.path.join(self.d, name)
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=s=%dx%d:r=%s:d=%d" % (W, H, RATE, seconds), "-f", "lavfi", "-i",
                        "sine=f=440:r=48000:d=%d" % seconds, "-shortest"] + video +
                       ["-c:a", "ac3", "-metadata:s:a:0", "language=eng", path], check=True)
        return path

    def render(self, src):
        vs = probe.video_stream(probe.probe(src))
        n = probe.packet_frame_count(src)
        sm = segmap.new_map(probe.fingerprint(src), os.path.basename(src), n * 1001 / 24000.0,
                            RATE, W, H)
        sm["media"].update(total_frames=n, active_area=[W, H, 0, 0], time_base="1/1000")
        sm.update(tier="PG", state="approved", cuts=[])
        base = {"bucket": "review", "coarse_boxes": [], "confidence": .93, "note": "",
                "shot_id": None, "sources": ["vidangel"], "tracks": None}
        sm["moments"] = [
            dict(base, id="m0000", category="violence", label="Graphic Violence", severity=1,
                 decision="blackout+mute", start_frame=100, end_frame=150, peak_frame=100,
                 vidangel={"heading": "Graphic Violence", "tags": [1]}),
            dict(base, id="m0001", category="language", label="profanity", severity=4,
                 decision="mute", start_frame=200, end_frame=212, peak_frame=200, text="damn")]
        path = os.path.join(self.d, "map.json")
        segmap.save(sm, path, "2026-12-28T00:00:00Z")
        out, report = pass2.run(path, src, out_dir=os.path.join(self.d, "out"), summaries=False,
                                sound_fill=False)
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual(probe.packet_frame_count(out), n)
        got = probe.video_stream(probe.probe(out))
        self.assertEqual((got["codec_name"], got["pix_fmt"]), ("hevc", "yuv420p10le"))
        self.assertIsNone(probe.dv_info(got))
        self.assertEqual(probe.colours_of(got), probe.colours_of(vs))
        return got, report

    def test_an_hdr10_film(self):
        src = self.film("Hdr (2020) [2160p HEVC 10bit AC3 2.0].mkv",
                        ["-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
                         "-x265-params", "keyint=24:min-keyint=24:open-gop=0:log-level=error:" + PQ])
        _got, report = self.render(src)
        self.assertGreater(report["stages"]["plan"]["copy_frames"], 0)       # still not re-encoded
        self.assertIn("mastering display carried through", report["verify"])

    def test_an_8_bit_h264_film_that_names_its_colours(self):
        src = self.film("Sdr (2019) [1080p BluRay x264 AC3 2.0].mkv",
                        ["-vf", "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv",
                         "-c:v", "libx264", "-preset", "ultrafast", "-bf", "2", "-pix_fmt", "yuv420p"])
        got, report = self.render(src)
        self.assertEqual(got.get("color_transfer"), "bt709")
        self.assertEqual(report["stages"]["plan"]["copy_frames"], 0)

    def test_an_h264_film_that_names_none(self):
        self.render(self.film("Plain (2019) [1080p WEBRip x264 AAC 2.0].mkv",
                              ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]))

    def test_a_film_whose_keyframes_are_open_is_re_encoded_not_refused(self):
        """x265 leaves its keyframes open unless told otherwise, so most home-made rips are. A
        copied stretch cannot be joined there (render.KEYFRAME_NALS), and the film used to be
        given up on for it."""
        src = self.film("Rip (2018) [1080p BluRay HEVC 10bit AAC 2.0].mkv",
                        ["-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
                         "-x265-params", "keyint=24:min-keyint=24:open-gop=1:bframes=4:scenecut=0:"
                                         "log-level=error"])
        _got, report = self.render(src)
        self.assertEqual(report["stages"]["plan"]["copy_frames"], 0)
        self.assertIn("cannot be joined", report["not_copied"])


if __name__ == "__main__":
    unittest.main()
