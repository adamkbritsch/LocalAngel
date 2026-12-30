"""Settings. Each test names the way a setting would have failed Adam without it."""

import json
import os
import shutil
import tempfile
import unittest

import settings as st


# The whole-number settings at their defaults (2026-12-27, from Visionary's Advanced settings).
NUMBERS = {"download_attempts": 3}


class Harness(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "settings.json")
        # The module default too, so nothing here can ever read or write ~/.expurgate.
        self._real = st.STATE_DIR
        st.STATE_DIR = self.d

    def tearDown(self):
        st.STATE_DIR = self._real
        shutil.rmtree(self.d, ignore_errors=True)

    def _write(self, doc):
        with open(self.path, "w") as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc))


class DefaultTests(Harness):
    def test_an_untouched_install_behaves_as_before_the_settings_existed(self):
        self.assertEqual(st.get_settings(self.path), {"plex_throttle": True, "yield_to_visionary": True,
                                                       "pause_for_ai_session": True,
                                                       "nas_network": "ethernet",
                                                       "deliver_to": "", "movie_folders": [], "show_folders": [], "download_attempts": 3,
                                                       "ai_summaries": True, "sound_fill": True})

    def test_the_default_path_follows_the_redirected_state_dir(self):
        self.assertEqual(st.path_for(), self.path)


class ValidatorTests(Harness):
    def test_only_an_explicit_false_turns_a_protection_off(self):
        for v in (True, 1, "yes", None, "garbage", [], {}):
            self.assertIs(st._protective_bool(v), True, v)
        for v in (False, 0, "0", "false", "False", "off", "no"):
            self.assertIs(st._protective_bool(v), False, v)

    def test_a_hand_edited_string_is_served_as_a_bool(self):
        """Visionary serves the raw file; a string where the app decodes a Bool fails the whole poll."""
        self._write({"plex_throttle": "off", "yield_to_visionary": "maybe"})
        self.assertEqual(st.get_settings(self.path), dict(NUMBERS, **{
            "plex_throttle": False, "yield_to_visionary": True, "pause_for_ai_session": True,
            "nas_network": "ethernet", "deliver_to": "", "movie_folders": [], "show_folders": [], "ai_summaries": True, "sound_fill": True}))

    def test_the_nas_network_is_one_of_three_or_ethernet_first(self):
        """2026-10-07: a hand-edited value the app cannot show must never reach its picker."""
        for v in ("ethernet", "wifi", "ethernet_only"):
            self.assertEqual(st._nas_network(v), v)
        for v in ("Ethernet", "cable", None, 3, True):
            self.assertEqual(st._nas_network(v), "ethernet")

    def test_deliver_to_is_a_plain_nas_folder_or_the_default(self):
        """A typo must never send a 40 GB edition somewhere nobody chose: anything that is not
        plainly an absolute folder falls back to "beside the original"."""
        self._write({"deliver_to": "/MediaVolume3/expurgate-out/"})
        self.assertEqual(st.deliver_to(self.path), "/MediaVolume3/expurgate-out")
        for bad in ("relative/folder", "/Media/../etc", "", None, 7, ["/Media"], "/Media/a\nb"):
            self._write({"deliver_to": bad})
            self.assertEqual(st.deliver_to(self.path), "", repr(bad))

    def test_unknown_keys_are_neither_served_nor_kept(self):
        self._write({"plex_throttle": False, "legacy_knob": 7})
        self.assertNotIn("legacy_knob", st.get_settings(self.path))
        st.set_settings({"another": 1}, self.path)
        with open(self.path) as f:
            self.assertEqual(set(json.load(f)), set(st.DEFAULT_SETTINGS))

    def test_a_corrupt_file_reads_as_the_defaults(self):
        self._write("{truncated")
        self.assertEqual(st.get_settings(self.path), st.DEFAULT_SETTINGS)


class FillTests(Harness):
    """THE FILL IS A SWITCH, on until switched off (2026-12-28; he asked for the fill:
    "you can use audio outside of that block to fill it in with ai")."""

    def test_the_fill_is_on_until_switched_off(self):
        self.assertIs(st.sound_fill(self.path), True)
        st.set_settings({"sound_fill": False}, self.path)
        self.assertIs(st.sound_fill(self.path), False)
        self.assertIs(st.ai_summaries(self.path), True)              # and nothing else moved
        st.set_settings({"sound_fill": True}, self.path)
        self.assertIs(st.sound_fill(self.path), True)

    def test_a_hand_edit_is_read_and_garbage_is_the_default(self):
        for v, want in (("off", False), ("no", False), (0, False), ("on", True), ("maybe", True),
                        (None, True), ([], True)):
            self._write({"sound_fill": v})
            self.assertIs(st.sound_fill(self.path), want, v)
        self._write("{not json")
        self.assertIs(st.sound_fill(self.path), True)


class SummaryTests(Harness):
    """AI SUMMARIES ARE A SWITCH (settings.py, decided 2026-12-27)."""

    def test_the_summaries_are_on_until_switched_off(self):
        self.assertIs(st.ai_summaries(self.path), True)
        st.set_settings({"ai_summaries": False}, self.path)
        self.assertIs(st.ai_summaries(self.path), False)
        st.set_settings({"ai_summaries": True}, self.path)
        self.assertIs(st.ai_summaries(self.path), True)

    def test_switching_them_off_leaves_every_other_setting_alone(self):
        before = st.get_settings(self.path)
        after = st.set_settings({"ai_summaries": False}, self.path)
        self.assertEqual(dict(after, ai_summaries=True), before)

    def test_a_hand_edit_is_read_and_a_typo_is_the_default(self):
        for v, want in (("off", False), ("no", False), (0, False), ("false", False),
                        ("on", True), ("yes", True), (1, True),
                        ("garbage", True), (None, True), ([], True)):
            self._write({"ai_summaries": v})
            self.assertIs(st.ai_summaries(self.path), want, v)

    def test_an_unreadable_file_reads_as_on(self):
        self._write("{not json")
        self.assertIs(st.ai_summaries(self.path), True)


class NumberTests(Harness):
    """The tries before a film is set aside (2026-12-27), the one whole-number setting."""

    def test_the_default_is_what_the_code_did_before_it_was_a_setting(self):
        import runners
        self.assertEqual(st.DEFAULT_SETTINGS["download_attempts"], runners.DOWNLOAD_ATTEMPTS)

    def test_every_number_has_a_range_and_its_default_is_inside_it(self):
        self.assertEqual(sorted(st.RANGES), sorted(NUMBERS))
        for k, (lo, hi) in st.RANGES.items():
            self.assertTrue(lo <= st.DEFAULT_SETTINGS[k] <= hi, k)

    def test_nothing_about_one_machine_is_a_setting(self):
        """2026-12-27: a charger's watts and a disk floor were settings for a day. Both were one
        MacBook's numbers, and the engine is as often the Ally, where the watts cannot even be
        read. Room is worked out per film instead (diskroom.py)."""
        for gone in ("min_free_gb", "min_adapter_watts"):
            self.assertNotIn(gone, st.DEFAULT_SETTINGS)
            self.assertNotIn(gone, st.get_settings(self.path))

    def test_a_number_is_saved_and_read_back(self):
        st.set_settings({"download_attempts": 5}, self.path)
        self.assertEqual(st.whole("download_attempts", self.path), 5)

    def test_a_number_outside_its_range_is_pulled_to_the_nearest_end(self):
        """A hand-edited 0 tries is one try, never none."""
        for wrote, reads in ((0, 1), (-4, 1), (9000, 20)):
            self._write({"download_attempts": wrote})
            self.assertEqual(st.get_settings(self.path)["download_attempts"], reads)

    def test_what_is_not_a_number_is_the_default(self):
        """The app decodes this as Int: a true, a word or a list would fail its whole poll."""
        for junk in (True, False, None, "lots", [], {}, float("nan"), float("inf")):
            self._write({"download_attempts": junk})
            self.assertEqual(st.get_settings(self.path)["download_attempts"], 3, repr(junk))

    def test_a_number_typed_as_text_or_with_a_fraction_is_still_that_number(self):
        for wrote in ("4", 4.0, 4.9):
            self._write({"download_attempts": wrote})
            got = st.get_settings(self.path)["download_attempts"]
            self.assertEqual((got, type(got)), (4, int), repr(wrote))

    def test_an_unreadable_file_reads_as_the_default(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(st.whole("download_attempts", self.path), 3)


class FolderListTests(Harness):
    def test_a_list_keeps_what_is_plainly_a_folder_once(self):
        self._write({"movie_folders": ["/A/Films/", "films", 7, "/A/Films", "/B"], "show_folders": "/C"})
        got = st.get_settings(self.path)
        self.assertEqual((got["movie_folders"], got["show_folders"]), (["/A/Films", "/B"], []))


class WriteTests(Harness):
    def test_a_partial_update_keeps_the_rest(self):
        st.set_settings({"yield_to_visionary": False}, self.path)
        out = st.set_settings({"plex_throttle": False}, self.path)
        self.assertEqual(out, dict(NUMBERS, **{
            "plex_throttle": False, "yield_to_visionary": False, "pause_for_ai_session": True,
            "nas_network": "ethernet", "deliver_to": "", "movie_folders": [], "show_folders": [], "ai_summaries": True, "sound_fill": True}))

    def test_the_write_is_atomic(self):
        st.set_settings({"plex_throttle": False}, self.path)
        self.assertFalse(os.path.exists(self.path + ".part"))
        self.assertEqual(sorted(os.listdir(self.d)), ["settings.json"])


class LiveReadTests(Harness):
    def test_a_change_applies_at_the_next_read(self):
        self.assertTrue(st.plex_throttle())
        st.set_settings({"plex_throttle": False})
        self.assertFalse(st.plex_throttle())
        self.assertTrue(st.yield_to_visionary())


if __name__ == "__main__":
    unittest.main()
