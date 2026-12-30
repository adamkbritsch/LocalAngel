"""The FTP layer's pure parts, and the guarantee about what it deliberately cannot do."""

import ftplib
import json
import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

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

    def test_the_only_deletes_are_of_the_upload_target_and_its_own_stage(self):
        """2026-10-07 port: uploads stage at the share root and rename into place, so the stage is the
        one other name upload() may delete — built from `final` alone — and every delete goes through
        the idempotent _drop, which is the module's only DELE."""
        import inspect
        import re
        src = inspect.getsource(transfer.upload)
        self.assertEqual(set(re.findall(r"_drop\(ftp, (\w+)\)", src)), {"final", "stage"})
        self.assertNotIn("ftp.delete(", src)
        self.assertIn("stage = stage_path_for(final)", src)
        self.assertIn('os.path.basename(local_file)', src)
        module = inspect.getsource(transfer)
        self.assertEqual(module.count("ftp.delete("), 1)
        self.assertIn("ftp.delete(path)", inspect.getsource(transfer._drop))
        # discard_stage deletes only the stage of a given final name
        self.assertIn("stage = stage_path_for(final)", inspect.getsource(transfer.discard_stage))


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
        e = self._connect_with({"192.168.1.10": socket.timeout("timed out"),
                                "nas.local": socket.gaierror(8, "nodename nor servname provided")})
        # The class is spelled "timeout" on Python 3.9 and "TimeoutError" from 3.10 (the Ally
        # runs 3.13): the same exception, named by whichever interpreter raised it.
        self.assertIn("192.168.1.10: %s: timed out" % socket.timeout.__name__, str(e))
        self.assertIn("nas.local: gaierror", str(e))
        self.assertIsInstance(e, ftplib.Error)

    def test_a_nas_that_refused_the_password_has_answered(self):
        """Its other addresses only timed out: that is no NAS to wait for."""
        import socket
        e = self._connect_with({"192.168.1.10": ftplib.error_perm("530 Login incorrect"),
                                "nas.local": socket.timeout("timed out")})
        self.assertIsInstance(e, ftplib.error_perm)
        self.assertIn("530", str(e))

    def test_one_host_keeps_its_own_exception(self):
        import socket
        e = self._connect_with({"192.168.1.10": socket.timeout("timed out")})
        self.assertIsInstance(e, socket.timeout)


class ListingTests(unittest.TestCase):
    """A folder that could not be read is never an empty one: browsing said "nothing to filter" of it, and
    VidAngel's pages marked every film of a volume that had timed out as still to be downloaded."""

    def test_a_folder_that_does_not_answer_raises(self):
        for exc in (TimeoutError("timed out"), ftplib.error_perm("550 No such directory")):
            ftp = mock.Mock(**{"mlsd.side_effect": exc, "nlst.side_effect": exc})
            with self.assertRaises(type(exc)):
                transfer.ftp_listdir_typed(ftp, "/MediaVolume2/Movies")

    def test_a_server_without_mlsd_still_lists(self):
        ftp = mock.Mock(**{"mlsd.side_effect": ftplib.error_perm("500 unknown command"), "nlst.return_value": ["/m/One", "/m/Two.mkv"]})
        self.assertEqual(transfer.ftp_listdir_typed(ftp, "/m"), [("One", 0, False), ("Two.mkv", 0, False)])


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
        transfer.connect = lambda *a, **kw: _FTP()
        try:
            got, why = transfer.fetch_sidecars("/Movies/Drive (2011)/Drive (2011).mkv", d,
                                               subtitles.match_sidecars)
        finally:
            transfer.connect = real
        self.assertEqual(got, [("Drive (2011).en.srt", "full")])
        self.assertEqual(fetched, ["RETR /Movies/Drive (2011)/Drive (2011).en.srt"])
        self.assertTrue(os.path.exists(os.path.join(d, "Drive (2011).en.srt")))

    def test_a_look_that_failed_is_not_there_are_none(self):
        """Both read as "no subtitle files", and the film was scanned without them for good (2026-12-29)."""
        with mock.patch.object(transfer, "connect", side_effect=ftplib.error_perm("530 Login incorrect")):
            got, why = transfer.fetch_sidecars("/M/a.mkv", "/tmp/x", lambda f, n: [])
        self.assertIsNone(got)
        self.assertIn("530", why)
        with mock.patch.object(transfer, "connect"), \
                mock.patch.object(transfer, "ftp_listdir_typed", return_value=[("a.mkv", 5, False)]):
            self.assertEqual(transfer.fetch_sidecars("/M/a.mkv", "/tmp/x", lambda f, n: [])[0], [])

    def test_the_look_waits_for_a_nas_that_is_away_and_hears_deactivate(self):
        stop, waits = threading.Event(), []
        with mock.patch.object(transfer, "connect", side_effect=ConnectionRefusedError(111, "refused")):
            got, _why = transfer.fetch_sidecars("/M/a.mkv", "/tmp/x", lambda f, n: [], abort=stop,
                                                on_wait=lambda why: (waits.append(why), stop.set()))
        self.assertEqual((got, waits), (None, [transfer.AWAY]))

class _Conn(object):
    """A fake PASV data connection over `data[rest:]`, which can drop after `drop_after` bytes."""

    def __init__(self, data, rest, drop_after=None, sink=None):
        self.data, self.pos, self.drop_after, self.sent, self.sink = data, rest or 0, drop_after, 0, sink

    def settimeout(self, t):
        pass

    def recv(self, n):
        if self.drop_after is not None and self.sent >= self.drop_after:
            raise OSError("connection reset")
        n = min(n, len(self.data) - self.pos)
        if self.drop_after is not None:
            n = min(n, self.drop_after - self.sent)
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        self.sent += n
        return b

    def sendall(self, b):
        self.sink(b)

    def send(self, b):
        self.sink(bytes(b))
        return len(b)

    def close(self):
        pass


class _Harness(unittest.TestCase):
    """Every transfer test runs with fakes for connect, the link and the pauses — never the NAS."""

    def setUp(self):
        import naslink
        self.d = tempfile.mkdtemp()
        self.saved = (transfer.connect, transfer.nas_hosts, transfer.FAIL_PAUSE_SECS,
                      transfer.NOLINK_POLL_SECS, transfer.verify_copy, naslink.priority_setting)
        transfer.nas_hosts = lambda: ["nas.local"]
        transfer.FAIL_PAUSE_SECS = 0
        transfer.NOLINK_POLL_SECS = 0
        naslink.priority_setting = lambda: "ethernet"
        self.verified = []
        transfer.verify_copy = lambda local, remote, abort=None, on_wait=None: self.verified.append(remote)
        self.real_head = transfer._same_head
        self.head = True
        transfer._same_head = lambda local, remote, have, abort=None, on_wait=None: self.head

    def tearDown(self):
        import naslink
        (transfer.connect, transfer.nas_hosts, transfer.FAIL_PAUSE_SECS,
         transfer.NOLINK_POLL_SECS, transfer.verify_copy, naslink.priority_setting) = self.saved
        transfer._same_head = self.real_head


class DownloadResumeTests(_Harness):
    """2026-10-07: a restarted app truncated a finished 47 GB download and fetched it again; then the
    port to Visionary's resumable legs."""

    def _run(self, data, have, drops=(), size=None, abort=None, on_progress=None):
        local = os.path.join(self.d, "film.mkv")
        if have is not None:
            with open(local, "wb") as f:
                f.write(have)
        rests, drops = [], list(drops)

        class _F(object):
            def voidcmd(self, cmd):
                return "200"

            def size(self, path):
                if size == "unknown":
                    raise ftplib.error_perm("550 no")
                return len(data)

            def mlsd(self, path):
                return [("another film", {})]

            def transfercmd(self, cmd, rest=None):
                rests.append(rest)
                return _Conn(data, rest, drops.pop(0) if drops else None)

            def quit(self):
                pass

            def close(self):
                pass
        transfer.connect = lambda timeout=None, lan_only=False, abort=None: _F()
        ok, path, why = transfer.download("/M/film.mkv", self.d, abort=abort, on_progress=on_progress)
        got = None
        if os.path.exists(local):
            with open(local, "rb") as f:
                got = f.read()
        return ok, got, rests, why

    def test_a_renamed_film_is_saved_under_the_name_it_was_queued_with(self):
        """Magnet renamed the file on the NAS (renames.py); the local copy keeps the film's own
        name, so a partial download and the scan folder found by that name still belong to it."""
        data = b"y" * 64

        class _F(object):
            def voidcmd(self, cmd):
                return "200"

            def size(self, path):
                return len(data) if path == "/M/film [DV].mkv" else None

            def transfercmd(self, cmd, rest=None):
                assert cmd == "RETR /M/film [DV].mkv", cmd
                return _Conn(data, rest, None)

            def quit(self):
                pass

            def close(self):
                pass
        transfer.connect = lambda timeout=None, lan_only=False, abort=None: _F()
        ok, path, why = transfer.download("/M/film [DV].mkv", self.d, local_name="film.mkv")
        self.assertTrue(ok, why)
        self.assertEqual(path, os.path.join(self.d, "film.mkv"))
        self.assertEqual(os.listdir(self.d), ["film.mkv"])
        self.assertEqual(self.verified, ["/M/film [DV].mkv"])       # checked against the NAS file

    def test_a_complete_file_is_not_fetched_again_but_is_verified(self):
        ok, got, rests, why = self._run(b"x" * 100, b"x" * 100)
        self.assertTrue(ok)
        self.assertEqual(rests, [])
        self.assertIn("already downloaded", why)
        self.assertEqual(self.verified, ["/M/film.mkv"])
        # ...and says so in a way the runner can ask about: a film already on this disk is
        # not a download that took no time (2026-12-28).
        self.assertTrue(transfer.already_here(why))
        self.assertFalse(transfer.already_here("downloaded 100 bytes (size and 8 sampled "
                                               "ranges verified) (continued from 40 bytes)"))
        self.assertFalse(transfer.already_here(None))

    def test_a_partial_file_continues_from_its_last_byte(self):
        data = bytes(range(256)) * 4
        ok, got, rests, why = self._run(data, data[:300])
        self.assertTrue(ok)
        self.assertEqual(got, data)
        self.assertEqual(rests, [300])

    def test_a_partial_of_some_other_file_is_never_appended_to(self):
        self.head = False
        data = bytes(range(256)) * 4
        ok, got, rests, why = self._run(data, b"\xff" * 300)
        self.assertTrue(ok, why)
        self.assertEqual(got, data)
        self.assertEqual(rests, [None])

    def test_a_longer_local_file_starts_over(self):
        ok, got, rests, _why = self._run(b"abc", b"abcdef")
        self.assertEqual((ok, got, rests), (True, b"abc", [None]))

    def test_a_dropped_leg_resumes_from_the_bytes_it_kept(self):
        data = bytes(range(256)) * 40
        ok, got, rests, why = self._run(data, None, drops=[1000])
        self.assertTrue(ok, why)
        self.assertEqual(got, data)
        self.assertEqual(rests, [None, 1000])

    def test_an_unknown_size_never_truncates_the_partial(self):
        """The old code reopened the partial "wb" when SIZE failed: 40 GB thrown away."""
        ok, got, rests, why = self._run(b"abcdef", b"abc", size="unknown")
        self.assertFalse(ok)
        self.assertEqual(got, b"abc")
        self.assertEqual(rests, [])

    def test_abort_keeps_the_bytes_to_continue_from(self):
        import threading
        ev = threading.Event()
        old = transfer.LIMIT_POLL_SECONDS
        transfer.LIMIT_POLL_SECONDS = 0
        try:
            data = b"z" * (3 * transfer.CHUNK)
            ok, got, rests, why = self._run(data, None, abort=ev, on_progress=lambda d, t: ev.set())
        finally:
            transfer.LIMIT_POLL_SECONDS = old
        self.assertFalse(ok)
        self.assertIn("kept", why)
        self.assertEqual(len(got), transfer.CHUNK)

    def test_a_copy_that_differs_is_deleted_not_resumed_onto(self):
        def bad(local, remote, abort=None, on_wait=None):
            raise transfer.Mismatch("differs")
        transfer.verify_copy = bad
        ok, got, rests, why = self._run(b"abc", None)
        self.assertFalse(ok)
        self.assertIsNone(got)
        self.assertIn("does not match", why)


class UploadTests(_Harness):
    """Staged at the share root, resumed, verified, renamed into place (Visionary's lane)."""

    def _nas(self, files, drops=()):
        drops = list(drops)
        log = []
        keep = []
        self.addCleanup(lambda: [x.close() for pair in keep for x in pair])

        class _F(object):
            def voidcmd(self, cmd):
                return "200"

            def size(self, path):
                if path not in files:
                    raise ftplib.error_perm("550 not there")
                return len(files[path])

            def mkd(self, path):
                log.append(("mkd", path))

            def rmd(self, path):
                log.append(("rmd", path))

            def transfercmd(self, cmd, rest=None):
                path = cmd.split(" ", 1)[1]
                files[path] = files.get(path, b"")[:rest or 0]
                log.append(("stor", path, rest))
                limit = drops.pop(0) if drops else None
                box = {"n": 0}

                def sink(b):
                    if limit is not None and box["n"] + len(b) > limit:
                        files[path] += b[:limit - box["n"]]
                        raise OSError("connection reset")
                    box["n"] += len(b)
                    files[path] += b
                return _Conn(b"", 0, sink=sink)

            def voidresp(self):
                return "226"

            @property
            def sock(self):
                # _await_reply selects on the control socket before reading the 226: a real,
                # readable socket stands in for it.
                import socket
                a, b = socket.socketpair()
                b.send(b"2")
                keep.append((a, b))
                return a

            def rename(self, a, b):
                files[b] = files.pop(a)
                log.append(("rename", a, b))

            def delete(self, path):
                files.pop(path, None)
                log.append(("delete", path))

            def quit(self):
                pass

            def close(self):
                pass
        transfer.connect = lambda timeout=None, lan_only=False, abort=None: _F()
        return log

    def _local(self, data):
        p = os.path.join(self.d, "Drive {edition-Filtered PG}.mkv")
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_a_fresh_upload_is_staged_then_renamed_into_place(self):
        files = {}
        log = self._nas(files)
        local = self._local(b"q" * 5000)
        ok, final, why = transfer.upload(local, "/MediaVolume2/Movies/Drive (2011)")
        self.assertTrue(ok, why)
        self.assertEqual(final, "/MediaVolume2/Movies/Drive (2011)/Drive {edition-Filtered PG}.mkv")
        stage = transfer.stage_path_for(final)
        self.assertTrue(stage.startswith("/MediaVolume2/_expurgate-tmp/"))
        self.assertEqual(files, {final: b"q" * 5000})
        self.assertIn(("rename", stage, final), log)
        self.assertEqual(self.verified, [stage])          # the STAGED copy is proven, then placed

    def test_a_dropped_leg_resumes_from_the_staged_size(self):
        files = {}
        log = self._nas(files, drops=[1200])
        local = self._local(bytes(range(256)) * 20)
        ok, final, why = transfer.upload(local, "/MediaVolume2/Movies/D")
        self.assertTrue(ok, why)
        self.assertEqual(files[final], bytes(range(256)) * 20)
        stors = [e for e in log if e[0] == "stor"]
        self.assertEqual([e[2] for e in stors], [None, 1200])

    def test_an_edition_already_on_the_nas_is_not_sent_again(self):
        final = "/MediaVolume2/Movies/D/Drive {edition-Filtered PG}.mkv"
        files = {final: b"q" * 10}
        log = self._nas(files)
        ok, _f, why = transfer.upload(self._local(b"q" * 10), "/MediaVolume2/Movies/D")
        self.assertTrue(ok)
        self.assertIn("not sent again", why)
        self.assertFalse([e for e in log if e[0] == "stor"])

    def test_nothing_appears_under_the_film_until_the_copy_is_proven(self):
        def bad(local, remote, abort=None, on_wait=None):
            raise transfer.Mismatch("differs")
        transfer.verify_copy = bad
        files = {}
        self._nas(files)
        ok, final, why = transfer.upload(self._local(b"q" * 50), "/MediaVolume2/Movies/D")
        self.assertFalse(ok)
        self.assertEqual(files, {})                         # stage deleted, final never written


class SampleRangeTests(unittest.TestCase):
    def test_head_tail_and_evenly_spaced_never_overlapping(self):
        size = 100 * 1024 * 1024
        r = transfer.sample_ranges(size)
        self.assertEqual(len(r), transfer.SAMPLES)
        self.assertEqual(r[0][0], 0)
        self.assertEqual(r[-1][0] + r[-1][1], size)
        for (a, n), (b, _m) in zip(r, r[1:]):
            self.assertLessEqual(a + n, b)

    def test_a_small_file_is_compared_whole(self):
        self.assertEqual(transfer.sample_ranges(10), [(0, 10)])
        self.assertEqual(transfer.sample_ranges(0), [])


class VerifyCopyTests(unittest.TestCase):
    def test_a_differing_range_is_a_mismatch(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "f")
        with open(p, "wb") as f:
            f.write(b"a" * 100)
        real = transfer._read_range
        transfer._read_range = lambda path, off, n, abort=None, on_wait=None: b"a" * (n - 1) + b"b"
        try:
            with self.assertRaises(transfer.Mismatch):
                transfer.verify_copy(p, "/M/f")
            transfer._read_range = lambda path, off, n, abort=None, on_wait=None: b"a" * n
            transfer.verify_copy(p, "/M/f")
        finally:
            transfer._read_range = real


class LegTests(unittest.TestCase):
    def setUp(self):
        self.saved = (transfer.FAIL_PAUSE_SECS, transfer.NOLINK_POLL_SECS)
        transfer.FAIL_PAUSE_SECS = transfer.NOLINK_POLL_SECS = 0

    def tearDown(self):
        transfer.FAIL_PAUSE_SECS, transfer.NOLINK_POLL_SECS = self.saved

    def test_a_relink_is_free_and_an_overload_wait_is_not_a_failure(self):
        """An overloaded NAS waits instead of spending attempts; a relink costs nothing."""
        have = [0]
        plan = [transfer._Relink(), transfer.NasBusy("busy"), None]
        waits = []

        def run_leg(start):
            step = plan.pop(0)
            if step is not None:
                raise step
            have[0] = 10
        err = transfer._legs(run_leg, lambda: have[0], 10, None, on_wait=waits.append)
        self.assertIsNone(err)
        self.assertEqual(waits, ["busy"])

    def test_no_cable_gives_the_gate_back_while_it_waits(self):
        """Review 2026-10-07: waiting for a cable while holding the cross-app gate blocked every
        other app's transfer while this one moved nothing."""
        calls, held = [], []
        real = transfer._link
        transfer._link = lambda: {"unavailable": False}

        def body():
            held.append(transfer._GATE.locked())
            calls.append(1)
            if len(calls) == 1:
                raise transfer.NoLink("no cable")
            return "done"
        waits = []
        try:
            out = transfer._gated(None, None, waits.append, body)
        finally:
            transfer._link = real
        self.assertEqual(out, "done")
        self.assertEqual(held, [True, True])
        self.assertFalse(transfer._GATE.locked())
        self.assertEqual(waits, ["no cable"])

    def test_the_stream_gate_is_asked_again_once_the_gate_is_held(self):
        answers = iter([True, False, True, True])      # block, now(busy), block, now(clear)
        seen = []

        def ready(block):
            seen.append(block)
            return next(answers)
        out = transfer._gated(ready, None, None, lambda: "ran")
        self.assertEqual(out, "ran")
        self.assertEqual(seen, [True, False, True, False])

    def test_twelve_dropped_legs_fail_the_transfer(self):
        calls = []

        def run_leg(start):
            calls.append(start)
            raise OSError("reset")
        err = transfer._legs(run_leg, lambda: 0, 10, None)
        self.assertEqual(len(calls), transfer.MAX_FAILURES)
        self.assertIn("reset", err)


class RouteTests(unittest.TestCase):
    def setUp(self):
        import naslink
        self.saved = (naslink.lan_route, transfer._config)

    def tearDown(self):
        import naslink
        naslink.lan_route, transfer._config = self.saved

    def test_a_proven_lan_route_goes_first_bound_to_its_link(self):
        import naslink
        naslink.lan_route = lambda hosts, wait=True: ("192.168.1.10", "192.168.1.20")
        transfer._config = lambda: {}
        order = transfer._route_order(["100.101.1.2", "nas.local"])
        self.assertEqual(order[0], ("192.168.1.10", "192.168.1.20"))
        self.assertEqual(order[1:], [("100.101.1.2", None), ("nas.local", None)])

    def test_a_forced_host_is_left_alone(self):
        import naslink
        naslink.lan_route = lambda hosts, wait=True: ("192.168.1.10", "192.168.1.20")
        transfer._config = lambda: {"ftp_host": "forced"}
        self.assertEqual(transfer._route_order(["forced"]), [("forced", None)])


class NotTheNasTests(unittest.TestCase):
    """Live-caught 2026-12-27: on another network numbered like home, the engine went to the
    device holding the NAS's address before any other host, ready to log in."""

    HOSTS = ["192.168.1.10", "100.101.1.2", "nas.local"]

    def setUp(self):
        import naslink
        self.saved = (naslink.lan_route, naslink.literal_refuted, naslink.learn, transfer._config,
                      transfer._WireFTP, transfer.nas_hosts, transfer.ftp_settings,
                      transfer._ensure_recovery)
        transfer._config = lambda: {}
        transfer.ftp_settings = lambda: {"port": 21, "user": "u", "passwd": "p"}
        transfer._ensure_recovery = lambda: False
        naslink.lan_route = lambda hosts, wait=True: None
        naslink.literal_refuted = lambda h, wait=True: h == "192.168.1.10"
        self.learned = []
        naslink.learn = self.learned.append
        self.tried = tried = []
        self.logins = logins = []

        class _Fake(object):
            encoding = None
            sock = None

            def connect(self, host, port, timeout=None, source_address=None):
                tried.append((host, source_address))
                self.host = host

            def login(self, user, passwd):
                logins.append(self.host)

            def sendcmd(self, cmd):
                return "200"

            def set_pasv(self, on):
                pass
        transfer._WireFTP = _Fake

    def tearDown(self):
        import naslink
        (naslink.lan_route, naslink.literal_refuted, naslink.learn, transfer._config,
         transfer._WireFTP, transfer.nas_hosts, transfer.ftp_settings,
         transfer._ensure_recovery) = self.saved

    def test_the_address_is_left_out_and_the_other_hosts_keep_their_order(self):
        self.assertEqual(transfer._route_order(self.HOSTS),
                         [("100.101.1.2", None), ("nas.local", None)])

    def test_at_home_nothing_changes(self):
        import naslink
        naslink.literal_refuted = lambda h, wait=True: False
        self.assertEqual(transfer._route_order(self.HOSTS), [(h, None) for h in self.HOSTS])

    def test_the_running_legs_check_passes_its_no_wait_on(self):
        import naslink
        seen = []
        naslink.literal_refuted = lambda h, wait=True: seen.append(wait) or False
        transfer._route_order(self.HOSTS, wait=False)
        self.assertEqual(set(seen), {False})

    def test_a_proof_by_another_route_still_goes_first(self):
        # the NAS's card was changed: its name proves the address, the stale record refuses the
        # bare literal, and the bound route is what is used
        import naslink
        naslink.lan_route = lambda hosts, wait=True: ("192.168.1.10", "192.168.1.20")
        self.assertEqual(transfer._route_order(self.HOSTS),
                         [("192.168.1.10", "192.168.1.20"), ("100.101.1.2", None), ("nas.local", None)])

    def test_a_check_that_breaks_never_keeps_a_film_off_the_nas(self):
        import naslink

        def boom(h, wait=True):
            raise RuntimeError("arp")
        naslink.literal_refuted = boom
        self.assertEqual(transfer._route_order(self.HOSTS), [(h, None) for h in self.HOSTS])

    def test_a_forced_host_is_still_his_call(self):
        transfer._config = lambda: {"ftp_host": "192.168.1.10"}
        self.assertEqual(transfer._route_order(["192.168.1.10"]), [("192.168.1.10", None)])

    def test_nothing_connects_or_logs_in_there(self):
        transfer.nas_hosts = lambda: list(self.HOSTS)
        ftp = transfer.connect()
        self.assertEqual(self.tried, [("100.101.1.2", None)])
        self.assertEqual(self.logins, ["100.101.1.2"])
        self.assertEqual(ftp.expurgate_route, "tailscale")

    def test_with_no_other_address_it_fails_with_the_reason_and_sends_nothing(self):
        transfer.nas_hosts = lambda: ["192.168.1.10"]
        with self.assertRaises(transfer.WrongDevice) as cm:
            transfer.connect()
        self.assertIn("another device answers at the NAS's address", str(cm.exception))
        self.assertEqual((self.tried, self.logins), ([], []))

    def test_a_bound_login_refreshes_the_record_too(self):
        import naslink
        naslink.lan_route = lambda hosts, wait=True: ("192.168.1.10", "192.168.1.20")
        transfer.nas_hosts = lambda: list(self.HOSTS)
        ftp = transfer.connect()
        self.assertEqual(self.tried, [("192.168.1.10", ("192.168.1.20", 0))])
        self.assertEqual(self.learned, ["192.168.1.10"])
        self.assertEqual(ftp.expurgate_route, "lan")


class BreakerTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(transfer._BREAKER)

    def tearDown(self):
        transfer._BREAKER.clear()
        transfer._BREAKER.update(self.saved)

    def test_while_open_a_quick_probe_is_refused_at_once(self):
        import time
        transfer._BREAKER.update(open=True, since=time.time(), until=time.time() + 30,
                                 login_secs=138, checking=True)
        with self.assertRaises(transfer.NasBusy) as cm:
            transfer.connect(timeout=5)
        self.assertIn("138 s", str(cm.exception))

    def test_a_healthy_login_closes_it(self):
        import time
        transfer._BREAKER.update(open=True, since=time.time(), until=time.time() + 30,
                                 checking=True)
        transfer._observe(0.4)
        self.assertIsNone(transfer.nas_busy())


class DisksNotUpTests(_Harness):
    """A NAS that has started again lets people in before its disks are up, and says "no such file" of
    every film on them. It counted as the film's own failure (2026-12-29)."""
    FILM = "/MediaVolume3/Movies/Drive (2011)/Drive (2011).mkv"

    def _nas(self, files, plan):
        """`plan`: True or False for each connection in turn, whether its disks are up; the last stands."""
        plan, self.looks = list(plan), []
        keep = []
        self.addCleanup(lambda: [x.close() for pair in keep for x in pair])

        class _F(object):
            def __init__(me):
                me.up = plan.pop(0) if len(plan) > 1 else plan[0]

            def voidcmd(me, cmd):
                return "200"

            def size(me, path):
                if not me.up or path not in files:
                    raise ftplib.error_perm("550 no such file")
                return len(files[path])

            def mlsd(me, path):
                self.looks.append(path)
                if not me.up:
                    raise ftplib.error_perm("550 no such folder")
                return [("Drive (2011)", {}), ("Heat (1995)", {})]

            def nlst(me, path):
                raise ftplib.error_perm("550 no such folder")

            def mkd(me, path):
                if not me.up:
                    raise ftplib.error_perm("550 no")

            rmd = mkd

            def transfercmd(me, cmd, rest=None):
                if not me.up:
                    raise ftplib.error_perm("550 no such file")
                word, path = cmd.split(" ", 1)
                if word == "RETR":
                    return _Conn(files[path], rest, 100)
                files[path] = files.get(path, b"")[:rest or 0]

                def sink(b):
                    files[path] += b
                return _Conn(b"", 0, sink=sink)

            def voidresp(me):
                return "226"

            @property
            def sock(me):
                a, b = socket.socketpair()
                b.send(b"2")
                keep.append((a, b))
                return a

            def rename(me, a, b):
                files[b] = files.pop(a)

            def quit(me):
                pass

            close = quit
        transfer.connect = lambda timeout=None, lan_only=False, abort=None: _F()

    def test_a_film_is_not_missing_while_its_volume_is(self):
        self._nas({self.FILM: b"x" * 50}, [False] * 30 + [True])
        waits = []
        ok, _path, why = transfer.download(self.FILM, self.d, on_wait=waits.append)
        self.assertTrue(ok, why)
        self.assertEqual(waits, [transfer.DISKS])                       # said once, not every poll
        self.assertEqual(set(self.looks), {"/MediaVolume3/Movies"})

    def test_a_restart_in_the_middle_of_a_film_costs_no_try(self):
        data = bytes(range(256))
        self._nas({self.FILM: data}, [True] * 3 + [False] * 30 + [True])
        ok, path, why = transfer.download(self.FILM, self.d)
        self.assertTrue(ok, why)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_an_edition_waits_for_the_disks_too(self):
        files = {}
        self._nas(files, [True] * 3 + [False] * 30 + [True])
        local = os.path.join(self.d, "Drive {edition-Filtered PG}.mkv")
        with open(local, "wb") as f:
            f.write(b"q" * 300)
        waits = []
        ok, final, why = transfer.upload(local, "/MediaVolume3/Movies/Drive (2011)", on_wait=waits.append)
        self.assertTrue(ok, why)
        self.assertEqual(files, {final: b"q" * 300})
        self.assertIn(transfer.DISKS, waits)

    def test_the_question_about_room_waits_for_them(self):
        self._nas({self.FILM: b"x" * 50}, [False, False, True])
        self.assertEqual(transfer.size(self.FILM), 50)

    def test_a_film_that_is_really_gone_is_said_at_once(self):
        self._nas({}, [True])
        waits = []
        ok, _path, why = transfer.download(self.FILM, self.d, on_wait=waits.append)
        self.assertFalse(ok)
        self.assertIn("not found on the NAS", why)
        self.assertEqual((waits, self.looks), ([], ["/MediaVolume3/Movies"]))

    def test_deactivate_is_heard_while_the_disks_come_up(self):
        stop = threading.Event()
        self._nas({}, [False])
        ok, _path, why = transfer.download(self.FILM, self.d, abort=stop, on_wait=lambda _why: stop.set())
        self.assertFalse(ok)
        self.assertIn("aborted", why)


class ReviewFixTests(unittest.TestCase):
    """The 2026-10-07 review of the transfer port, each finding pinned."""

    def setUp(self):
        self.saved = (transfer.NOLINK_POLL_SECS, transfer.connect)
        transfer.NOLINK_POLL_SECS = 0

    def tearDown(self):
        transfer.NOLINK_POLL_SECS, transfer.connect = self.saved

    def test_an_overloaded_nas_is_waited_out_by_short_exchanges(self):
        calls, waits = [], []

        class _F(object):
            def quit(self):
                pass

        def connect(timeout=15, lan_only=False, abort=None):
            calls.append(timeout)
            if len(calls) < 3:
                raise transfer.NasBusy("NAS overloaded")
            return _F()
        transfer.connect = connect
        self.assertEqual(transfer._short(lambda ftp: "answer", on_wait=waits.append), "answer")
        self.assertEqual(len(calls), 3)
        self.assertEqual(waits, ["NAS overloaded"])         # said once, not every poll

    def _away(self, *answers):
        """A NAS that gives connect() each of `answers` in turn, then a connection."""
        plan, self.calls = list(answers), []

        class _F(object):
            expurgate_route = "configured"

            def quit(self):
                pass

        def connect(timeout=15, lan_only=False, abort=None):
            self.calls.append(timeout)
            if plan:
                raise plan.pop(0)
            return _F()
        transfer.connect = connect

    AWAY = (ConnectionRefusedError(111, "Connection refused"), socket.timeout("timed out"), EOFError(),
            socket.gaierror(-2, "Name or service not known"), ftplib.error_temp("a: refused; b: timed out"),
            ftplib.error_temp("421 Service not available"))

    def test_a_nas_nobody_can_reach_is_waited_for(self):
        """A NAS restarted at night cost a film its three tries in a minute and a half, and the pipeline
        switched itself off (2026-12-29). However long it takes, and said once."""
        self._away(*(self.AWAY * 3))
        waits = []
        self.assertEqual(transfer._short(lambda ftp: "answer", on_wait=waits.append), "answer")
        self.assertEqual(len(self.calls), 19)
        self.assertEqual(waits, [transfer.AWAY])

    def test_a_leg_that_finds_no_nas_waits_too(self):
        import naslink
        with mock.patch.object(naslink, "priority_setting", return_value="auto"), \
                mock.patch.object(transfer, "_link", return_value={"bound": False}):
            self._away(*(self.AWAY * 3))
            have, waits = [0], []

            def run_leg(_start):
                transfer._connect_leg()
                have[0] = 10
            self.assertIsNone(transfer._legs(run_leg, lambda: have[0], 10, None, on_wait=waits.append))
        self.assertEqual(set(waits), {transfer.AWAY})

    def test_what_the_nas_answered_is_an_answer(self):
        for said in (ftplib.error_perm("530 Login incorrect"), transfer.WrongDevice("another device")):
            self._away(said)
            with self.assertRaises(type(said)):
                transfer._short(lambda ftp: "answer")
            self.assertEqual(len(self.calls), 1)

    def test_deactivate_is_heard_while_nobody_answers(self):
        stop = threading.Event()
        self._away(*(self.AWAY * 3))
        with self.assertRaises(transfer.Stopped):
            transfer._short(lambda ftp: "answer", abort=stop, on_wait=lambda _why: stop.set())
        self.assertEqual(len(self.calls), 1)

    def test_the_question_about_room_waits_and_says_so(self):
        self._away(*self.AWAY)
        waits = []
        with mock.patch.object(transfer, "_size_strict", return_value=7):
            self.assertEqual(transfer.size("/M/f.mkv", on_wait=waits.append), 7)
        self.assertEqual(waits, [transfer.AWAY])

    def test_verify_hears_deactivate_between_samples(self):
        import threading
        d = tempfile.mkdtemp()
        p = os.path.join(d, "f")
        with open(p, "wb") as f:
            f.write(b"a" * (20 * 1024 * 1024))
        ev = threading.Event()
        reads = []
        real = transfer._read_range

        def rr(path, off, n, abort=None, on_wait=None):
            reads.append(off)
            ev.set()
            return b"a" * n
        transfer._read_range = rr
        try:
            with self.assertRaises(transfer.Stopped):
                transfer.verify_copy(p, "/M/f", abort=ev)
        finally:
            transfer._read_range = real
        self.assertEqual(len(reads), 1)

    def test_a_dele_whose_reply_was_lost_is_not_a_failure(self):
        class _F(object):
            def delete(self, path):
                raise ftplib.error_perm("550 no such file")

            def voidcmd(self, cmd):
                return "200"

            def size(self, path):
                raise ftplib.error_perm("550 not there")
        transfer._drop(_F(), "/S/_expurgate-tmp/x.part")      # no exception

    def test_a_stalled_upload_send_hears_deactivate(self):
        import socket
        import threading
        ev = threading.Event()

        class _C(object):
            def settimeout(self, t):
                pass

            def send(self, b):
                ev.set()
                raise socket.timeout("stalled")
        write = transfer._sender(_C(), ev, 300, None)
        with self.assertRaises(transfer.Stopped):
            write(b"x" * 10)

    def test_a_nas_file_that_grows_mid_download_fails_and_keeps_its_bytes(self):
        d = tempfile.mkdtemp()
        sizes = iter([100, 100, 150])        # before, inside the gate, after the legs
        data = b"y" * 100

        class _F(object):
            def voidcmd(self, cmd):
                return "200"

            def size(self, path):
                return next(sizes)

            def transfercmd(self, cmd, rest=None):
                return _Conn(data, rest)

            def quit(self):
                pass

            def close(self):
                pass
        real = (transfer.verify_copy, transfer._link, transfer._relinker)
        transfer.connect = lambda timeout=None, lan_only=False, abort=None: _F()
        transfer.verify_copy = lambda *a, **k: None
        transfer._link = lambda: {"iface": None, "bound": False}
        transfer._relinker = lambda ftp: (lambda: False)
        try:
            ok, local, why = transfer.download("/M/film.mkv", d)
        finally:
            transfer.verify_copy, transfer._link, transfer._relinker = real
        self.assertFalse(ok)
        self.assertIn("changed size", why)
        self.assertEqual(os.path.getsize(local), 100)


class PatternNameTests(unittest.TestCase):
    """The NAS reads the path of a listing as a pattern, and one it steps into as it is."""

    class NAS:
        TREE = {"/": ["TV"], "/TV": ["What Now? (2001)", "Plain (2002)"], "/TV/What Now? (2001)": ["Season 1", "a.mkv"],
                "/TV/What Now? (2001)/Season 1": ["What Now S01E01.mkv", "What Now S01E02.mkv"], "/TV/Plain (2002)": ["b.mkv"]}

        def __init__(self, mlsd=True):
            self.at, self.speaks, self.steps = "/", mlsd, []

        def _names(self, path):
            if path and any(c in path for c in "[]*?{}"):
                return [path.rsplit("/", 1)[-1]]
            return self.TREE.get(path or self.at, [])

        def mlsd(self, path=""):
            if not self.speaks:
                raise ftplib.error_perm("500 unknown command")
            for n in self._names(path):
                yield n, {"type": "file" if n.endswith(".mkv") else "dir", "size": "9"}

        def nlst(self, *path):
            return self._names(*path or ("",))

        def cwd(self, path):
            self.steps.append(path)
            if path not in self.TREE:
                raise ftplib.error_perm("550 no such folder")
            self.at = path

    SHOW = "/TV/What Now? (2001)"

    def test_every_listing_shows_what_is_in_it(self):
        for speaks in (True, False):
            ftp = self.NAS(speaks)
            self.assertEqual(transfer.ftp_listdir(ftp, self.SHOW), ["Season 1", "a.mkv"])
            self.assertEqual([n for n, _s in transfer.ftp_listdir_sized(ftp, self.SHOW)], ["Season 1", "a.mkv"])
            self.assertEqual([n for n, _s, _d in transfer.ftp_listdir_typed(ftp, self.SHOW)], ["Season 1", "a.mkv"])
            self.assertEqual(ftp.at, "/", "and it stands at the top again")

    def test_a_shows_episodes_are_found_in_it(self):
        import series
        self.assertEqual([n for _d, n in series.ftp_walk_files(self.NAS(), self.SHOW, strict=True)], ["What Now S01E01.mkv", "What Now S01E02.mkv", "a.mkv"])

    def test_one_that_is_not_there_is_refused_and_a_plain_name_costs_no_step(self):
        ftp = self.NAS()
        with self.assertRaises(ftplib.error_perm):
            transfer.ftp_listdir_typed(ftp, "/TV/Gone? (2003)")
        ftp.steps = []
        self.assertEqual(transfer.ftp_listdir(ftp, "/TV/Plain (2002)"), ["b.mkv"])
        self.assertEqual(ftp.steps, [])


if __name__ == "__main__":
    unittest.main()
