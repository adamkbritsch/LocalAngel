"""The FTP layer's pure parts, and the guarantee about what it deliberately cannot do."""

import ftplib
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
        for k in ("EXPURGATE_NAS_FTP_HOST", "EXPURGATE_NAS_FTP_PORT",
                  "EXPURGATE_NAS_FTP_USER", "EXPURGATE_NAS_FTP_PASS"):
            os.environ.pop(k, None)

    def tearDown(self):
        transfer.CONFIG_FILE = self.real
        for k in ("EXPURGATE_NAS_FTP_HOST", "EXPURGATE_NAS_FTP_PORT"):
            os.environ.pop(k, None)

    def _write(self, doc):
        with open(transfer.CONFIG_FILE, "w") as f:
            json.dump(doc, f)

    def test_no_config_means_no_hosts_not_a_baked_in_address(self):
        # A public repo that ships someone's LAN address is a repo that quietly tries to reach it.
        self.assertEqual(transfer.nas_hosts(), [])

    def test_env_beats_config(self):
        self._write({"ftp_host": "from-config"})
        os.environ["EXPURGATE_NAS_FTP_HOST"] = "from-env"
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



class PacerTests(unittest.TestCase):
    """Rate pacing for the Plex throttle: hold a transfer to the cap, never pause it outright."""

    def _pacer(self, caps):
        import transfer
        self.t, self.slept, self.asked = {"now": 0.0}, [], []
        it = iter(caps)

        def limit():
            self.asked.append(self.t["now"])
            return next(it)

        def sleep(s):
            self.slept.append(s)
            self.t["now"] += s
        return transfer.Pacer(limit, clock=lambda: self.t["now"], sleep=sleep, poll=2)

    def test_no_limit_never_sleeps(self):
        import transfer
        p = transfer.Pacer(None, sleep=lambda s: self.fail("slept"))
        p.after(10 ** 9)

    def test_a_cap_holds_the_rate(self):
        p = self._pacer([100] * 10)
        p.after(50)                      # 50 bytes at 100 B/s: half a second ahead
        self.assertEqual(self.slept, [0.5])

    def test_the_cap_is_asked_for_only_every_poll(self):
        p = self._pacer([None] * 10)
        for _ in range(5):
            p.after(1)
            self.t["now"] += 0.5
        self.assertEqual(self.asked, [0.0, 2.0])

    def test_time_spent_asking_is_not_time_under_the_cap(self):
        """Review 2026-10-06: a 120 s stalled check became 3 GB of credit spent at line rate."""
        import transfer
        t, slept = {"now": 0.0}, []

        def limit():
            t["now"] += 120.0                 # the limit call itself stalls two minutes
            return 100

        def sleep(sec):
            slept.append(sec)
            t["now"] += sec
        p = transfer.Pacer(limit, clock=lambda: t["now"], sleep=sleep, poll=2)
        p.after(100)                          # one second's worth at the cap, right after the stall
        self.assertEqual(slept, [1.0])

    def test_a_stall_is_not_repaid_at_line_rate(self):
        import transfer
        t, slept = {"now": 0.0}, []

        def sleep(sec):
            slept.append(sec)
            t["now"] += sec
        p = transfer.Pacer(lambda: 100, clock=lambda: t["now"], sleep=sleep, poll=2)
        p.after(100)                          # 1 s ahead: sleeps 1
        t["now"] += 300.0                     # the NAS stalls for five minutes mid-transfer
        p.after(1)                            # credit far beyond one poll: forgotten
        p.after(100)                          # so the next second's worth is still paced
        self.assertGreaterEqual(len(slept), 2)
        self.assertAlmostEqual(slept[-1], 1.0, places=1)

    def test_lifting_the_cap_stops_the_sleeping(self):
        p = self._pacer([100, None])
        p.after(100)
        self.assertEqual(self.slept, [1.0])
        self.t["now"] += 2.0
        p.after(10 ** 6)
        self.assertEqual(self.slept, [1.0])



class ConnectErrorTests(unittest.TestCase):
    """2026-10-06: a LAN login timeout surfaced as the `.local` fallback's DNS error."""

    def _connect_with(self, failures):
        import socket
        real = (transfer._WireFTP, transfer.nas_hosts, transfer.ftp_settings)

        class _Fake(object):
            encoding = None

            def connect(self, host, port, timeout=None):
                raise failures[host]
        transfer._WireFTP = _Fake
        transfer.nas_hosts = lambda: list(failures)
        transfer.ftp_settings = lambda: {"port": 21, "user": "u", "passwd": "p"}
        try:
            transfer.connect()
        except Exception as e:  # noqa: BLE001
            return e
        finally:
            transfer._WireFTP, transfer.nas_hosts, transfer.ftp_settings = real
        self.fail("connect did not raise")

    def test_every_hosts_reason_is_named(self):
        import socket
        e = self._connect_with({"192.168.1.195": socket.timeout("timed out"),
                                "nas.local": socket.gaierror(8, "nodename nor servname provided")})
        self.assertIn("192.168.1.195: timeout: timed out", str(e))
        self.assertIn("nas.local: gaierror", str(e))
        self.assertIsInstance(e, ftplib.Error)

    def test_one_host_keeps_its_own_exception(self):
        import socket
        e = self._connect_with({"192.168.1.195": socket.timeout("timed out")})
        self.assertIsInstance(e, socket.timeout)


class SidecarFetchTests(unittest.TestCase):
    def test_matching_files_are_fetched_over_one_connection(self):
        import subtitles
        d = tempfile.mkdtemp()
        fetched = []

        class _FTP(object):
            def mlsd(self, path):
                return [("Drive (2011).mkv", {"type": "file", "size": "47000000000"}),
                        ("Drive (2011).en.srt", {"type": "file", "size": "50000"}),
                        ("Drive (2011).fr.srt", {"type": "file", "size": "50000"})]

            def retrbinary(self, cmd, cb):
                fetched.append(cmd)
                cb(b"1\n00:00:01,000 --> 00:00:02,000\nhi\n")

            def quit(self):
                pass
        real = transfer.connect
        transfer.connect = lambda timeout=None: _FTP()
        try:
            got, why = transfer.fetch_sidecars("/Movies/Drive (2011)/Drive (2011).mkv", d,
                                               subtitles.match_sidecars)
        finally:
            transfer.connect = real
        self.assertEqual(got, [("Drive (2011).en.srt", "full")])
        self.assertEqual(fetched, ["RETR /Movies/Drive (2011)/Drive (2011).en.srt"])
        self.assertTrue(os.path.exists(os.path.join(d, "Drive (2011).en.srt")))

    def test_a_failure_is_reported_never_raised(self):
        real = transfer.connect

        def boom(timeout=None):
            raise ftplib.error_temp("421 too many")
        transfer.connect = boom
        try:
            got, why = transfer.fetch_sidecars("/M/a.mkv", "/tmp/x", lambda f, n: [])
        finally:
            transfer.connect = real
        self.assertEqual(got, [])
        self.assertIn("421", why)

class DownloadResumeTests(unittest.TestCase):
    """2026-10-07: a restarted app truncated a finished 47 GB download and fetched it again."""

    def _ftp(self, data, rests):
        class _F(object):
            def sendcmd(self, cmd):
                if cmd.startswith("SIZE"):
                    return "213 %d" % len(data)
                return "200"

            def size(self, path):
                return len(data)

            def retrbinary(self, cmd, cb, blocksize=8192, rest=None):
                rests.append(rest)
                cb(data[int(rest or 0):])

            def voidcmd(self, cmd):
                return "200"

            def quit(self):
                pass
        return _F()

    def _run(self, data, have):
        d = tempfile.mkdtemp()
        local = os.path.join(d, "film.mkv")
        if have is not None:
            with open(local, "wb") as f:
                f.write(have)
        rests = []
        real = (transfer.connect, transfer.remote_size)
        transfer.connect = lambda timeout=None: self._ftp(data, rests)
        transfer.remote_size = lambda ftp, path: len(data)
        try:
            ok, path, why = transfer.download("/M/film.mkv", d)
        finally:
            transfer.connect, transfer.remote_size = real
        with open(local, "rb") as f:
            return ok, f.read(), rests, why

    def test_a_complete_file_is_not_fetched_again(self):
        ok, got, rests, why = self._run(b"x" * 100, b"x" * 100)
        self.assertTrue(ok)
        self.assertEqual(rests, [])
        self.assertIn("already downloaded", why)

    def test_a_partial_file_continues_from_its_last_byte(self):
        data = bytes(range(256)) * 4
        ok, got, rests, why = self._run(data, data[:300])
        self.assertTrue(ok)
        self.assertEqual(got, data)
        self.assertEqual(rests, [300])

    def test_a_longer_local_file_starts_over(self):
        ok, got, rests, _why = self._run(b"abc", b"abcdef")
        self.assertEqual((ok, got, rests), (True, b"abc", [None]))

if __name__ == "__main__":
    unittest.main()
