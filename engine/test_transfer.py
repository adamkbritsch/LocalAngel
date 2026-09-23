"""The FTP layer's pure parts, and the guarantee about what it deliberately cannot do."""

import json
import os
import tempfile
import unittest

import transfer


class WireNameTests(unittest.TestCase):
    def test_ascii_is_untouched(self):
        self.assertEqual(transfer.to_wire("/Media/Movies/Arrival (2016).mkv"),
                         "/Media/Movies/Arrival (2016).mkv")

    def test_an_en_dash_becomes_wire_bytes_instead_of_raising(self):
        # This exact character froze Visionary's state poll, and with it the whole UI.
        wire = transfer.to_wire("/Media/Kurzgesagt – In a Nutshell/a.mkv")
        wire.encode("latin-1")                       # must not raise
        self.assertNotIn("–", wire)

    def test_display_name_inverts_to_wire(self):
        real = "/Media/Kurzgesagt – In a Nutshell/a.mkv"
        self.assertEqual(transfer.display_name(transfer.to_wire(real)), real)

    def test_a_latin1_only_name_round_trips_unchanged(self):
        # A stray 0xa1 byte must survive: RETR needs the exact bytes back.
        self.assertEqual(transfer.to_wire("/Media/café.mkv"), "/Media/café.mkv")

    def test_non_strings_pass_through(self):
        self.assertIsNone(transfer.to_wire(None))
        self.assertIsNone(transfer.display_name(None))


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.real = transfer.CONFIG_FILE
        transfer.CONFIG_FILE = os.path.join(self.tmp, "config.json")
        for k in ("DISCRETION_NAS_FTP_HOST", "DISCRETION_NAS_FTP_PORT",
                  "DISCRETION_NAS_FTP_USER", "DISCRETION_NAS_FTP_PASS"):
            os.environ.pop(k, None)

    def tearDown(self):
        transfer.CONFIG_FILE = self.real
        for k in ("DISCRETION_NAS_FTP_HOST", "DISCRETION_NAS_FTP_PORT"):
            os.environ.pop(k, None)

    def _write(self, doc):
        with open(transfer.CONFIG_FILE, "w") as f:
            json.dump(doc, f)

    def test_no_config_means_no_hosts_not_a_baked_in_address(self):
        # A public repo that ships someone's LAN address is a repo that quietly tries to reach it.
        self.assertEqual(transfer.nas_hosts(), [])

    def test_env_beats_config(self):
        self._write({"ftp_host": "from-config"})
        os.environ["DISCRETION_NAS_FTP_HOST"] = "from-env"
        self.assertEqual(transfer.nas_hosts(), ["from-env"])

    def test_host_list_is_tried_in_order(self):
        self._write({"ftp_hosts": ["first", "second"]})
        self.assertEqual(transfer.nas_hosts(), ["first", "second"])

    def test_single_host_overrides_the_list(self):
        self._write({"ftp_host": "only", "ftp_hosts": ["a", "b"]})
        self.assertEqual(transfer.nas_hosts(), ["only"])

    def test_corrupt_config_is_empty_not_an_exception(self):
        with open(transfer.CONFIG_FILE, "w") as f:
            f.write("{not json")
        self.assertEqual(transfer.nas_hosts(), [])
        self.assertEqual(transfer.ftp_settings()["port"], 21)


class SafetyTests(unittest.TestCase):
    def test_the_module_cannot_overwrite_an_original(self):
        """Discretion's first hard rule, enforced by ABSENCE rather than by discipline.

        Visionary's transfer.py has `replace_original` and `delete_tree`, and they are correct
        there — its whole job is for the upscale to stand in for the source. Porting them here
        would leave a loaded gun on the table for the sake of symmetry."""
        for name in ("replace_original", "delete_tree", "_rmtree", "_safe_delete_path"):
            self.assertFalse(hasattr(transfer, name),
                             "%s must not exist in Discretion's transfer" % name)

    def test_the_only_delete_is_of_the_upload_target_itself(self):
        import inspect
        src = inspect.getsource(transfer.upload)
        self.assertIn("ftp.delete(final)", src)
        self.assertEqual(src.count("ftp.delete("), 1)
        # `final` is built from the local file's own basename, which by construction carries
        # the {edition-Filtered ...} tag — so it can never name an original.
        self.assertIn('os.path.basename(local_file)', src)


if __name__ == "__main__":
    unittest.main()
