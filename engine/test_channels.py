"""Per-channel muting. Every test here corresponds to a measurement taken on a real 7.1 film track,
because the failure mode is a mute that sounds almost right."""

import unittest

import channels


class LayoutTests(unittest.TestCase):
    def test_known_layouts_have_ffmpegs_own_channel_order(self):
        self.assertEqual(channels.channel_names("7.1"),
                         ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"))
        self.assertEqual(channels.channel_names("5.1"), ("FL", "FR", "FC", "LFE", "BL", "BR"))
        self.assertEqual(channels.channel_names("5.1(side)"),
                         ("FL", "FR", "FC", "LFE", "SL", "SR"))

    def test_an_unknown_layout_falls_back_on_the_channel_count(self):
        """ffprobe reports things like "downmix"; an unknown spelling must not become mono."""
        self.assertEqual(len(channels.channel_names("downmix", 6)), 6)

    def test_an_unknown_layout_with_no_count_is_empty_not_a_guess(self):
        self.assertEqual(channels.channel_names("whatever"), ())


class DialogueTests(unittest.TestCase):
    def test_a_film_mix_mutes_the_centre_channel_only(self):
        """Measured on 90 s of a real 7.1 mix: FC sits 10.6 dB above the front L/R average."""
        chans, isolated, note = channels.dialogue_channels("7.1")
        self.assertEqual(chans, ("FC",))
        self.assertTrue(isolated)
        self.assertIn("keep playing", note)

    def test_stereo_cannot_isolate_dialogue_and_says_so(self):
        """The one case per-channel muting cannot help. A quiet downgrade is not acceptable for the
        one thing the tool promises to do carefully."""
        chans, isolated, note = channels.dialogue_channels("stereo")
        self.assertEqual(chans, ("FL", "FR"))
        self.assertFalse(isolated)
        self.assertIn("no centre channel", note)

    def test_mono_is_its_own_centre(self):
        chans, isolated, _n = channels.dialogue_channels("mono")
        self.assertEqual(chans, ("FC",))
        self.assertTrue(isolated)

    def test_an_unknown_layout_refuses_rather_than_muting_everything(self):
        chans, isolated, note = channels.dialogue_channels("nonsense")
        self.assertEqual(chans, ())
        self.assertFalse(isolated)
        self.assertIn("cannot mute by speaker", note)


class ShippingLayoutTests(unittest.TestCase):
    def test_seven_one_ships_as_five_one_because_eac3_has_no_seven_one(self):
        """Read off this ffmpeg's own encoder capability list, not assumed."""
        self.assertEqual(channels.output_layout("7.1"), "5.1")
        self.assertEqual(channels.MAX_ENCODER_CHANNELS, 6)

    def test_five_one_ships_unchanged(self):
        self.assertEqual(channels.output_layout("5.1"), "5.1")
        self.assertEqual(channels.output_layout("5.1(side)"), "5.1(side)")

    def test_stereo_ships_unchanged(self):
        self.assertEqual(channels.output_layout("stereo"), "stereo")


class PlacementTests(unittest.TestCase):
    def test_sides_and_backs_are_the_same_speaker_to_a_listener(self):
        """A downmix folds SL into BL. Without this equivalence a mute measured on a 7.1 source's SL
        aimed at a channel the shipped 5.1 file does not have, and was dropped in silence."""
        names = channels.channel_names("5.1")
        self.assertEqual(channels.place("SL", names), "BL")
        self.assertEqual(channels.place("SR", names), "BR")
        self.assertEqual(channels.place("BL", channels.channel_names("5.1(side)")), "SL")

    def test_a_channel_that_exists_is_used_as_is(self):
        self.assertEqual(channels.place("FC", channels.channel_names("5.1")), "FC")

    def test_an_atmos_height_channel_cannot_be_placed(self):
        self.assertIsNone(channels.place("TFL", channels.channel_names("5.1")))


class FilterTests(unittest.TestCase):
    def test_the_downmix_comes_before_the_gate(self):
        """The correction to a version that looked right and was measurably wrong: muting BL in a 7.1
        input pulled the shipped SL from -34.7 dB only to -59.8 dB, because the fold carried BL's
        silence in while SL's own content stayed — an audible remnant."""
        r = channels.build_channel_mute_filter("7.1", {"FC": [(1.0, 2.0)]})
        self.assertIn("aformat=channel_layouts=5.1", r["filter"])
        self.assertLess(r["filter"].index("aformat"), r["filter"].index("channelsplit"))
        self.assertEqual(r["layout"], "5.1")

    def test_no_downmix_no_aformat(self):
        r = channels.build_channel_mute_filter("5.1", {"FC": [(1.0, 2.0)]})
        self.assertNotIn("aformat", r["filter"])

    def test_a_requested_channel_is_mapped_into_the_shipping_layout(self):
        r = channels.build_channel_mute_filter("7.1", {"SL": [(1.0, 2.0)]})
        self.assertEqual(r["muted_channels"], ["BL"])
        self.assertIn("[cBL]volume=", r["filter"])

    def test_an_unplaceable_channel_is_REPORTED_not_dropped(self):
        r = channels.build_channel_mute_filter("7.1", {"TFL": [(1.0, 2.0)]})
        self.assertEqual(r["unplaceable"], ["TFL"])
        self.assertEqual(r["muted_channels"], [])

    def test_untouched_channels_pass_through_with_no_filter_between(self):
        """Literally untouched: nothing should resample a channel nobody asked to change."""
        r = channels.build_channel_mute_filter("5.1", {"FC": [(1.0, 2.0)]})
        for ch in ("FL", "FR", "LFE", "BL", "BR"):
            self.assertNotIn("[c%s]volume=" % ch, r["filter"])
            self.assertIn("[c%s]" % ch, r["filter"])

    def test_several_ranges_on_one_channel_become_one_expression(self):
        r = channels.build_channel_mute_filter("5.1", {"FC": [(1.0, 2.0), (5.0, 6.0)]})
        self.assertIn("between(t,1.000,2.000)+between(t,5.000,6.000)", r["filter"])

    def test_more_words_than_ffmpeg_nests_are_still_one_gate_it_accepts(self):
        """Pulp Fiction mutes 522 words at its defaults. Written as one flat sum the centre
        channel's gate was 522 deep and ffmpeg takes 100: the audio stage failed, after the
        encode (found 2026-12-27, before any film got that far)."""
        import ffexpr
        ranges = [(i * 10.0, i * 10.0 + 0.4) for i in range(522)]
        f = channels.build_channel_mute_filter("5.1", {"FC": ranges})["filter"]
        want = ffexpr.any_of(["between(t,%.3f,%.3f)" % r for r in ranges])
        self.assertIn("[cFC]volume=enable='%s':volume=0[mFC]" % want, f)
        self.assertNotIn("+".join("between(t,%.3f,%.3f)" % r for r in ranges[:ffexpr.FLAT + 1]), f)

    def test_the_sound_is_regrouped_into_short_frames_before_any_gate(self):
        """A gate switches per audio frame, so its timing was the source codec's frame: 32 ms
        late on AC-3, 85 on FLAC (measured 2026-12-27), against a word's 80 ms of lead."""
        for layout in ("5.1", "7.1"):
            f = channels.build_channel_mute_filter(layout, {"FC": [(1.0, 2.0)]})["filter"]
            self.assertIn(channels.REGROUP, f)
            self.assertLess(f.index(channels.REGROUP), f.index("channelsplit"))
        self.assertLessEqual(channels.GATE_FRAME_SAMPLES / 48000.0, 0.005)

    def test_an_empty_or_inverted_range_is_ignored(self):
        r = channels.build_channel_mute_filter("5.1", {"FC": [(2.0, 2.0), (5.0, 4.0)]})
        self.assertEqual(r["muted_channels"], [])
        self.assertNotIn("volume=", r["filter"])

    def test_no_mutes_still_produces_a_valid_passthrough_graph(self):
        r = channels.build_channel_mute_filter("5.1", {})
        self.assertIn("channelsplit", r["filter"])
        self.assertIn("join=inputs=6", r["filter"])
        self.assertNotIn("volume=", r["filter"])

    def test_an_unknown_layout_with_no_count_returns_none(self):
        self.assertIsNone(channels.build_channel_mute_filter("nonsense", {"FC": [(1, 2)]},
                                                            out_layout="nonsense"))


class EnergyTests(unittest.TestCase):
    def test_the_loudest_channels_are_those_within_six_dB_of_the_peak(self):
        """A gunshot is panned, not confined the way dialogue is; 6 dB is the narrowest window that
        does not leave an audible remnant in the channel next door."""
        got = channels.loudest_channels({"FL": -20.0, "FR": -24.0, "FC": -40.0, "BL": -50.0})
        self.assertEqual(got, ("FL", "FR"))

    def test_effectively_silent_channels_are_never_loudest(self):
        """An LFE at -120 dB must not be "within 6 dB" of anything by accident."""
        got = channels.loudest_channels({"FC": -119.0, "LFE": -120.0})
        self.assertEqual(got, ())

    def test_all_silent_is_empty_not_everything(self):
        self.assertEqual(channels.loudest_channels({"FL": None, "FR": float("-inf")}), ())

    def test_astats_is_parsed_from_info_level_output(self):
        """astats prints at INFO, not ERROR — a `-v error` invocation produces no statistics at all,
        which looked like a broken filter for a while."""
        cmd = channels.build_probe_command("ffmpeg", "a.mka", 0, 2, 10.0, 1.5)
        self.assertEqual(cmd[cmd.index("-v") + 1], "info")
        self.assertIn("pan=mono|c0=c2,astats=metadata=1:reset=0", cmd)

    def test_rms_parsing_handles_minus_infinity(self):
        self.assertEqual(channels.parse_rms_db("RMS level dB: -inf"), float("-inf"))
        self.assertAlmostEqual(channels.parse_rms_db("RMS level dB: -32.115477"), -32.115477)
        self.assertIsNone(channels.parse_rms_db("nothing here"))

    def test_it_takes_the_LAST_reading(self):
        """astats prints per-channel blocks then an overall one; the last is the one that summarises
        the whole window."""
        self.assertAlmostEqual(channels.parse_rms_db(
            "RMS level dB: -10.0\nRMS level dB: -20.0"), -20.0)


if __name__ == "__main__":
    unittest.main()
