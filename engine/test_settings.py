"""Settings. Each test names the way a setting would have failed Adam without it."""

import json
import os
import shutil
import tempfile
import unittest

import settings as st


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
                                                       "deliver_to": ""})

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
        self.assertEqual(st.get_settings(self.path), {"plex_throttle": False, "yield_to_visionary": True,
                                                       "pause_for_ai_session": True,
                                                       "nas_network": "ethernet", "deliver_to": ""})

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


class WriteTests(Harness):
    def test_a_partial_update_keeps_the_rest(self):
        st.set_settings({"yield_to_visionary": False}, self.path)
        out = st.set_settings({"plex_throttle": False}, self.path)
        self.assertEqual(out, {"plex_throttle": False, "yield_to_visionary": False,
                               "pause_for_ai_session": True, "nas_network": "ethernet", "deliver_to": ""})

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
